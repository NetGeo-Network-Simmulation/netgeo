"""NetGeo rackmount 3D — headless Blender asset pipeline (Sesi 3a).

Run:  blender --background --python tools/blender/build_assets.py
Output: frontend/public/3d/*.glb (committed — this script is the source of
truth; the .glb files are its reproducible output, not a manual export).

Every dimension below is sourced from docs/design/24-DEVICE-PHYSICAL-SPEC.md
§2.a/§2.c (SFF-8432 Rev 5.1, SFF-8663 Rev 1.7, Senko LC datasheet — all
"V"/"V(2nd)" status, opened & read directly, not the vendor's own CAD). Models
are authored from scratch here; no vendor 3D asset is imported (legal
boundary — datasheets are a dimension reference only).

Axis convention: each part is authored with its LENGTH along Blender's local
Z (the exporter's default "+Y Up" conversion rotates Blender Z -> glTF/three.js
Y), so the exported mesh's local +Y is the connector's plug-in axis — the
axis rack3d.ts already aligns to a cable's tangent via
`Quaternion.setFromUnitVectors(Vector3(0,1,0), inward)`. The origin sits at
the connector/cage datum. Cable-side bodies extend in -Z (-> -Y after
export); pluggable module shells may also extend in +Z into the chassis.

Scope (NG-PH3D 3a + physical wave 2): only dimension-VERIFIED parts are
modelled with real numbers. QSFP-DD/XFP/FC/ST/E2000/IEC power connectors
stay UNVERIFIED and are deliberately not built here. MPO is represented only
as an interface cue inside an MSA-sized QSFP module; no unsourced standalone
MPO plug envelope is claimed. MikroTik's official
product pages/brochures verify the outer dimensions and port counts for the
CCR2004-1G-12S+2XS, CRS317-1G-16S+RM and CRS328-24P-4S+RM. Their precise
vent/faceplate offsets are not published, so the ventilation pattern below is
only a visual-proportion cue from official product imagery. Front ports remain
catalog/anchor geometry in rack3d.ts: that keeps cable picking exact and avoids
duplicating a decorative Blender port field over the live port instances.

Outdoor placement track (Slice 5 + 7, see tower-structure-taxonomy.md memory):
adds the outdoor NEMA cabinet + tower structure meshes. These use a DIFFERENT
origin convention from the connector boots above — origin at the BASE centre
(bottom face, X/Y centred), since a site sits this chassis/structure directly
on the ground/pad rather than keying off a cable tip. Each part is still
authored with its vertical extent along local Z (base at Z=0), so the same
+Y-up export rotation lands it upright with the base at Y=0.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

bpy.context.preferences.edit.undo_steps = 0  # no undo history: every build is a one-way trip
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fidelity_devices

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..'))
OUT_DIR = os.path.join(PROJECT_ROOT, 'frontend', 'public', '3d')
QA_DIR = os.path.join(PROJECT_ROOT, '.qa')


# Per-device rebuilds (run_blender.py build <stem>): when set, only GLBs whose file stem is listed are written; every
# other builder still runs (cheap) but exports nothing, so a targeted rebuild never rewrites unrelated models.
EXPORT_ONLY = None
EXPORTED = set()
EXPORTED_ALL = set()
# Distance from a builder's f0/r0 plane out to the true envelope plane (see _detail_panels): cavity walls run from the
# panel face (plane + 1 mm) out to the envelope. clear_scene() resets it to 0 for builders with their own shells.
_FACE_RECESS = 0.0


def _export_allowed(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    EXPORTED_ALL.add(stem)
    if EXPORT_ONLY is not None and stem not in EXPORT_ONLY:
        print('skip', filename)
        return False
    EXPORTED.add(stem)
    return True


def clear_scene():
    global _FACE_RECESS
    _FACE_RECESS = 0.0
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.objects):
        for block in list(coll):
            if block.users == 0:
                coll.remove(block)


def add_material(obj, name, rgb):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get('Principled BSDF')
    if bsdf:
        bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
        bsdf.inputs['Roughness'].default_value = 0.45
    obj.data.materials.append(mat)


def box(name, sx, sy, sz, cz):
    """A box sx(X) x sy(Y) x sz(Z), centred in X/Y, spanning [cz-sz, cz] in Z.

    primitive_cube_add(size=1) already spans exactly [-0.5, 0.5] (edge length
    1), so `scale` is set directly to the target edge lengths — not halved.
    """
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj = bpy.context.object
    obj.name = name
    obj.scale = (sx, sy, sz)
    obj.location = (0, 0, cz - sz / 2)
    bpy.ops.object.transform_apply(location=True, scale=True)
    return obj


def cube_at(name, sx, sy, sz, x=0.0, y=0.0, z=0.0):
    """Axis-aligned box centred at an explicit point."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z))
    obj = bpy.context.object
    obj.name = name
    obj.scale = (sx, sy, sz)
    bpy.ops.object.transform_apply(location=True, scale=True)
    return obj


def cut_chassis_vents(body, name, w, d, h, top_rows, side_rows):
    """Cut a low-poly ventilation pattern without changing the verified envelope.

    Counts/spacing are representative proportions from the vendor's official
    product imagery, not dimension claims. All cutters are joined and applied
    in one Boolean so the committed GLB remains a single cached geometry.
    """
    cutters = []
    top_pitch = min(0.012, max(0.007, (w * 0.42) / max(1, top_rows)))
    for row_y in (-d * 0.24, d * 0.24):
        for i in range(top_rows):
            x = (i - (top_rows - 1) / 2) * top_pitch
            cutters.append(cube_at(
                f'{name}-top-vent-{len(cutters)}',
                top_pitch * 0.46, min(0.055, d * 0.22), 0.004,
                x, row_y, h / 2,
            ))
    for side in (-1, 1):
        for i in range(side_rows):
            y = (i - (side_rows - 1) / 2) * min(0.018, d * 0.08)
            cutters.append(cube_at(
                f'{name}-side-vent-{side}-{i}',
                0.004, min(0.011, d * 0.05), h * 0.16,
                side * w / 2, y, 0,
            ))
    cutter = join(cutters, f'{name}-vent-cutters')
    mod = body.modifiers.new('vent-cutouts', 'BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.solver = 'EXACT'
    mod.object = cutter
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)


def build_mikrotik_chassis(name, filename, w, d, h, top_rows, side_rows):
    """Verified case envelope plus non-dimensional ventilation cues."""
    clear_scene()
    body = box(name, w, d, h, h / 2)
    bevel = body.modifiers.new('sheet-metal-edge', 'BEVEL')
    bevel.width = 0.0012
    bevel.segments = 2
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    cut_chassis_vents(body, name, w, d, h, top_rows, side_rows)
    add_material(body, 'warm-powder-coated-steel', (0.73, 0.72, 0.69))
    export_glb(body, filename)


def frustum(name, r_top, r_bottom, sz, cz, sides=8):
    """A tapered N-gon barrel: radius r_top at Z=cz down to r_bottom at Z=cz-sz."""
    bpy.ops.mesh.primitive_cone_add(vertices=sides, radius1=r_bottom, radius2=r_top, depth=sz, location=(0, 0, cz - sz / 2))
    obj = bpy.context.object
    obj.name = name
    obj.rotation_euler = (0, 0, 0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return obj


def strut(name, p0, p1, thickness):
    """A thin square-cross-section bar connecting world-space points p0 -> p1 (metres/units).
    Generalises box() (which only ever spans vertically) to an arbitrary 3D edge — same
    align-to-direction technique rack3d.ts already uses in three.js for cable tangents
    (`Quaternion.setFromUnitVectors`). Used for lattice-tower legs and cross-bracing."""
    p0v, p1v = Vector(p0), Vector(p1)
    length = (p1v - p0v).length
    mid = (p0v + p1v) / 2
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj = bpy.context.object
    obj.name = name
    obj.scale = (thickness, thickness, length)
    obj.location = mid
    direction = (p1v - p0v).normalized()
    obj.rotation_euler = Vector((0, 0, 1)).rotation_difference(direction).to_euler()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return obj


def join(objs, name):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    joined = bpy.context.object
    joined.name = name
    return joined


def export_glb(obj, filename):
    if not _export_allowed(filename):
        return
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, filename)
    bpy.ops.export_scene.gltf(
        filepath=path,
        use_selection=True,
        export_format='GLB',
        export_apply=True,
        export_yup=True,
        export_vertex_color='ACTIVE' if obj.data.color_attributes else 'NONE',
        export_active_vertex_color_when_no_material=True,
    )
    print('wrote', path)


def paint_vc(obj, rgb):
    """Flat linear vertex colour (COLOR_0): the viewer multiplies it by the per-instance tint, so white = tintable."""
    attr = obj.data.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
    attr.data.foreach_set('color', [*rgb, 1.0] * len(attr.data))
    obj.data.color_attributes.active_color = attr
    return obj


def painted_box(name, dims, centre, material, rgb, metallic=0.0):
    """Small material-preserving visual part; positions use Blender X/Y/Z."""
    return paint(cube_at(name, *dims, *centre), material, rgb, metallic)


def painted_cylinder(name, radius, depth, centre, material, rgb, metallic=0.0):
    """Cylinder whose axis runs along Blender Y (front/back), e.g. a button."""
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=radius, depth=depth,
                                        location=centre, rotation=(math.pi / 2, 0, 0))
    obj = bpy.context.object
    obj.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return paint(obj, material, rgb, metallic)


def paint(obj, material, rgb, metallic=0.0):
    mat = bpy.data.materials.get(material)
    if mat is None:
        mat = bpy.data.materials.new(material)
        mat.diffuse_color = (*rgb, 1)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get('Principled BSDF')
        bsdf.inputs['Base Color'].default_value = (*rgb, 1)
        bsdf.inputs['Metallic'].default_value = metallic
        # bare metal (cages, screws, nickel) stays glossy; painted / powder-coated / plastic parts are matte (RC4 r2 renders)
        bsdf.inputs['Roughness'].default_value = 0.38 if metallic >= 0.4 else 0.72
    obj.data.materials.append(mat)
    return obj


def front_legend(name, label, x, z, size=0.003):
    """Embossed front lettering, converted to mesh for glTF portability."""
    bpy.ops.object.text_add(location=(x, -0.0655, z), rotation=(math.pi / 2, 0, 0))
    obj = bpy.context.object
    obj.name = name
    obj.data.body = label
    obj.data.size = size
    obj.data.align_x = 'CENTER'
    obj.data.extrude = 0.00003
    bpy.ops.object.convert(target='MESH')
    mat = bpy.data.materials.get('silk-grey')
    if mat is None:
        mat = bpy.data.materials.new('silk-grey')
        mat.diffuse_color = (0.54, 0.57, 0.59, 1)
    obj.data.materials.append(mat)


def top_legend(name, label, x, y, size=0.007):
    bpy.ops.object.text_add(location=(x, y, 0.0072))
    obj = bpy.context.object
    obj.name = name
    obj.data.body = label
    obj.data.size = size
    bpy.ops.object.convert(target='MESH')
    mat = bpy.data.materials.get('silk-grey')
    if mat is None:
        mat = bpy.data.materials.new('silk-grey')
        mat.diffuse_color = (0.54, 0.57, 0.59, 1)
    obj.data.materials.append(mat)


def export_visual_glb(filename, predicate=lambda obj: True):
    """Keep separate mesh materials: a merged, recoloured geometry loses them. `port_NNN` hook empties ride along."""
    if not _export_allowed(filename):
        return
    bpy.ops.object.select_all(action='DESELECT')
    hooks = False
    for obj in bpy.context.scene.objects:
        if obj.type == 'MESH' and predicate(obj):
            obj.select_set(True)
        elif obj.type == 'EMPTY' and obj.name.startswith(('port_', 'btn_', 'scr_')):
            obj.select_set(True)
            hooks = True
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, filename)
    bpy.ops.export_scene.gltf(filepath=path, use_selection=True, export_format='GLB', export_apply=True,
                              export_yup=True, **({'export_extras': True} if hooks else {}), **({'export_vertex_color': 'ACTIVE'} if any(m.type == 'MESH' and 'Col' in m.data.color_attributes for m in bpy.context.selected_objects) else {}))
    print('wrote', path)


def compact_scene_by_material(prefix):
    """Collapse repeated visual parts to one mesh per material/draw call."""
    groups = {}
    for obj in list(bpy.context.scene.objects):
        if obj.type != 'MESH' or not obj.data.materials:
            continue
        if any(mat is None for mat in obj.data.materials):
            continue
        key = tuple(mat.name for mat in obj.data.materials)
        groups.setdefault(key, []).append(obj)
    for index, objs in enumerate(groups.values()):
        if len(objs) > 1:
            join(objs, f'{prefix}-material-{index}')


def build_rb5009_k79():
    """RB5009UG+S+IN device body, authored entirely in Blender (the K-79 kit lives in fidelity_k79.py).

    Sourced: RB5009 outer 220x125x22 mm and port TYPES/COUNTS from
    https://mikrotik.com/product/rb5009ug_s_in ; K-79 supports up to four
    units/1U from https://mikrotik.com/product/rb5009_mount and its assembly
    PDF https://cdn.mikrotik.com/web-assets/product_files/K79_230513.pdf .
    482.6 mm rack face width and 44.45 mm 1U height are EIA-310 nominal.
    All K-79 offsets, hole sizes, grille/fin pitch, port pitch, and metal
    thickness are PROPORTIONAL art cues from the official product imagery,
    not verified hole/ear dimensions. The GLB has NO logical ports: rack3d's catalog anchors
    remain the only cable/picking targets.

    Blender -Y is the front; glTF export converts it to three.js +Z.
    """
    clear_scene()
    black = (0.056, 0.061, 0.067)
    charcoal = (0.10, 0.11, 0.12)
    rim = (0.33, 0.35, 0.36)
    gold = (0.56, 0.39, 0.16)
    blue = (0.018, 0.30, 0.58)
    # Exact device envelope; smaller inserts never extend its bounds.
    painted_box('rb5009-anodized-chassis', (0.220, 0.125, 0.018),
                (0, 0, -0.002), 'black-anodized-aluminium', black, 0.65)
    # Top/rear passive heat sink ribs. These sit on the silhouette, inset so
    # the 220x125x22 mm measured envelope remains exact.
    for i in range(21):
        x = -0.103 + i * 0.0103
        painted_box(f'heatsink-top-{i}', (0.0033, 0.073, 0.004),
                    (x, 0.020, 0.009), 'heatsink-ribs', charcoal, 0.52)
        painted_box(f'heatsink-rear-{i}', (0.0033, 0.0021, 0.013),
                    (x, 0.0614, 0), 'heatsink-ribs', charcoal, 0.52)
    top_legend('mikrotik-top-mark', 'MikroTik', -0.094, -0.048)
    top_legend('rb5009-top-mark', 'RB5009', -0.094, -0.057, 0.0035)
    # Left-to-right front order visible on MikroTik's RB5009/K-79 image:
    # DC jack, SFP+, USB-A, 2.5G RJ45, then Ethernet 2-8.
    front_y = -0.0630
    def socket(name, x, width, height, insert, insert_name):
        painted_box(name+'-bezel', (width+0.002, 0.0014, height+0.002),
                    (x, front_y, 0), 'socket-nickel', rim, 0.5)
        painted_box(name+'-mouth', (width, 0.0016, height),
                    (x, front_y-0.0009, 0), 'socket-shadow', (0.005, 0.006, 0.008))
        painted_box(name+'-insert', (width*0.66, 0.0006, height*0.19),
                    (x, front_y-0.0020, -height*0.27), insert_name, insert)
    socket('dc-input', -0.100, 0.007, 0.008, gold, 'contact-gold')
    socket('sfpplus-1', -0.083, 0.014, 0.010, charcoal, 'heatsink-ribs')
    socket('usb-a-3', -0.061, 0.012, 0.007, blue, 'usb-blue')
    painted_box('sfpplus-cage-lip', (0.015, 0.001, 0.001),
                (-0.083, front_y-0.0022, 0.0055), 'socket-nickel', rim, 0.5)
    painted_box('usb-a-blue-tongue', (0.009, 0.0008, 0.002),
                (-0.061, front_y-0.0023, -0.0015), 'usb-blue', blue)
    front_legend('label-dc', 'DC', -0.100, -0.009, 0.0022)
    front_legend('label-sfp', 'SFP+', -0.083, -0.009, 0.0022)
    front_legend('label-usb', 'USB', -0.061, -0.009, 0.0022)
    for n in range(8):
        x = -0.039 + n * 0.0193
        speed = '2p5g' if n == 0 else '1g'
        socket(f'ether{n+1}-{speed}', x, 0.014, 0.012, gold, 'contact-gold')
        for pin in range(6):
            painted_box(f'ether{n+1}-contact-{pin}', (0.0008, 0.0007, 0.002),
                        (x-0.0045+pin*0.0018, front_y-0.0022, -0.001),
                        'contact-gold', gold, 0.6)
        painted_box(f'ether{n+1}-link-led', (0.002, 0.0007, 0.001),
                    (x-0.005, front_y-0.002, 0.008), 'led-green',
                    (0.05, 0.55, 0.22))
        front_legend(f'label-ether{n+1}', '2.5G' if n == 0 else str(n+1),
                     x, -0.009, 0.0022)
    # Third powering option is a side 2-pin terminal, separate from the
    # front DC jack and never represented as a network interface.
    painted_box('side-2pin-terminal', (0.001, 0.010, 0.008),
                (0.1095, 0.030, -0.001), 'terminal-green', (0.10, 0.27, 0.13))
    painted_box('front-power-led', (0.002, 0.0007, 0.001),
                (-0.107, front_y-0.002, 0.008), 'led-green', (0.05, 0.55, 0.22))
    # The K-79 kit is a separate package built by fidelity_k79.py (`run_blender.py build k79`).
    export_visual_glb('brands/mikrotik/rb5009ug-s-in.glb')


def render_rb5009_preview():
    """Optional local QA render, never bundled in the app."""
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 24
    scene.render.resolution_x, scene.render.resolution_y = 1500, 700
    scene.render.resolution_percentage = 100
    scene.world.color = (0.025, 0.025, 0.025)
    bpy.ops.object.camera_add(location=(0.51, -0.55, 0.35))
    camera = bpy.context.object
    direction = Vector((0, 0, 0)) - camera.location
    camera.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    camera.data.type = 'ORTHO'
    camera.data.ortho_scale = 0.63
    scene.camera = camera
    bpy.ops.object.light_add(type='AREA', location=(0, -0.3, 0.55))
    bpy.context.object.data.energy = 8
    bpy.context.object.data.shape = 'RECTANGLE'
    bpy.context.object.data.size = 0.7
    bpy.context.object.data.size_y = 0.4
    scene.render.filepath = '/tmp/netgeo-rb5009-k79-preview.png'
    bpy.ops.render.render(write_still=True)


# ─── RJ45 plug + boot (§2.a "RJ45 — DIKOREKSI Sesi 1b", V(2nd)) ────────────
# Molex 1300478008 drawing: 52.2mm overall, 11.68mm mating width,
# 13.8mm overmould body, 5-9mm accepted cable. Source:
# https://www.molex.com/content/dam/molex/molex-dot-com/products/automated/
# en-us/salesdrawingpdf/130/130047/1300478008_sd.pdf
def bevelled(name, dims, centre, rgb, bevel=0.0006, segments=2):
    """Moulded-plastic block: bevelled edges that catch the light, painted with a flat vertex colour (white = tinted by the viewer)."""
    obj = cube_at(name, *dims, *centre)
    if bevel:
        mod = obj.modifiers.new('edge', 'BEVEL')
        mod.width, mod.segments, mod.limit_method = bevel, segments, 'ANGLE'
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)
        for poly in obj.data.polygons:
            poly.use_smooth = True
        # flat faces keep flat normals, only the rounded edges blend
        weighted = obj.modifiers.new('normals', 'WEIGHTED_NORMAL')
        weighted.keep_sharp = False
        bpy.ops.object.modifier_apply(modifier=weighted.name)
    return paint_vc(obj, rgb)


def lathe(name, profile, rgb, x=0.0, y=0.0, sides=16, open_front=False):
    """Turned part along Z from (z, radius) pairs."""
    import bmesh
    bm = bmesh.new()
    loops = [[bm.verts.new((x + r * math.cos(2 * math.pi * i / sides), y + r * math.sin(2 * math.pi * i / sides), z))
              for i in range(sides)] for z, r in profile]
    for lo, hi in zip(loops, loops[1:]):
        for i in range(sides):
            bm.faces.new((lo[i], lo[(i + 1) % sides], hi[(i + 1) % sides], hi[i]))
    if not open_front:
        bm.faces.new(loops[0])
    bm.faces.new(loops[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(40))
    return paint_vc(obj, rgb)


def sloped_bar(name, dims, centre, tilt, rgb, bevel=0.0003):
    """Bevelled bar tilted about X: latch levers and thumb tabs."""
    bar = bevelled(name, dims, (0, 0, 0), rgb, bevel, 1)
    bar.location = centre
    bar.rotation_euler = (math.radians(tilt), 0, 0)
    bpy.context.view_layer.objects.active = bar
    bpy.ops.object.select_all(action='DESELECT')
    bar.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True)
    return bar


WHITE = (1.0, 1.0, 1.0)


def rj45_plug_parts(z0=0.0):
    """Clear 8P8C body (11.68 mm mating width) with its eight blades, conductors and latch; nose at z0, contacts on -Y."""
    CLEAR, GOLD = (0.42, 0.45, 0.49), (0.62, 0.36, 0.05)
    pairs = [(0.75, 0.45, 0.25), (0.75, 0.22, 0.03), (0.45, 0.68, 0.45), (0.06, 0.16, 0.55),
             (0.45, 0.55, 0.75), (0.04, 0.35, 0.10), (0.60, 0.48, 0.38), (0.22, 0.10, 0.04)]
    parts = [bevelled('rj45-body', (0.01168, 0.0066, 0.0200), (0, -0.0009, z0 - 0.0100), CLEAR, 0.0004)]
    for i in range(8):
        x = (i - 3.5) * 0.00102
        parts.append(bevelled('rj45-blade', (0.00045, 0.0010, 0.0045), (x, -0.0040, z0 - 0.0035), GOLD, 0))
        parts.append(bevelled('rj45-conductor', (0.00082, 0.0003, 0.0110), (x, -0.00425, z0 - 0.0125), pairs[i], 0))
    parts.append(sloped_bar('rj45-latch', (0.0062, 0.0010, 0.0150), (0, 0.0041, z0 - 0.0085), 9, CLEAR))
    return parts


def build_rj45():
    """Clear RJ45 plug. Tip at the origin, body towards -Z; latch on +Y (the bottom of a rack port). The moulded hood that covers
    its rear half is a separate GLB (connector-rj45-hood.glb), tinted with the jacket colour."""
    clear_scene()
    obj = join(rj45_plug_parts(), 'rj45-connector')
    add_material(obj, 'rj45-housing', (0.42, 0.45, 0.49))
    export_glb(obj, 'boot-rj45.glb')


def build_rj45_hood():
    """Moulded snagless hood of a patch cord (same frame as boot-rj45.glb): rear block, side grips, raised guard over the latch.
    The flexible ribbed boot behind it is swept along the cable at run time (cableGeometry.ts)."""
    clear_scene()
    parts = [bevelled('hood-block', (0.0127, 0.0092, 0.0088), (0, -0.0003, -0.0184), WHITE, 0.0014, 3),
             bevelled('hood-collar', (0.0116, 0.0084, 0.0020), (0, -0.0003, -0.0133), WHITE, 0.0006),
             bevelled('hood-latch-guard', (0.0072, 0.0030, 0.0085), (0, 0.0050, -0.0182), WHITE, 0.0010, 2)]
    for side in (-1, 1):
        for k in range(3):
            parts.append(bevelled('hood-grip', (0.0006, 0.0060, 0.0007), (side * 0.0064, -0.0003, -0.0162 - k * 0.0018), WHITE, 0))
    parts.append(lathe('hood-neck', [(-0.0222, 0.0046), (-0.0232, 0.0045)], WHITE, y=-0.0001))
    obj = join(parts, 'rj45-hood')
    add_material(obj, 'rj45-hood', WHITE)
    export_glb(obj, 'connector-rj45-hood.glb')


# ─── LC simplex connector + boot (§2.a "LC (simplex)", V — Senko datasheet)─
# SENKO duplex family: 54mm length; 12.0mm overall front width and 11.0mm
# overall height; 6.25mm ferrule pitch and 8.6mm body are subdimensions.
# The family drawing also specifies a 2mm cable. Source:
# https://www.senko.com/wp-content/uploads/2024/08/DS-LC-000006-RevA-EN.pdf
def lc_duplex_parts(z0=0.0):
    """Two LC plugs 6.25 mm apart in a duplex clip, noses at z0: square nose with a ceramic ferrule, wider body, sprung latch
    with its trigger, crimp collar. White parts take the polish colour (blue UPC, green APC, aqua/violet multimode)."""
    PALE, CERAMIC, STEEL = (0.72, 0.72, 0.70), (0.90, 0.90, 0.86), (0.55, 0.55, 0.56)
    parts = []
    for side in (-1, 1):
        x = side * 0.003125
        parts += [
            lathe('lc-ferrule', [(z0 + 0.0, 0.00062), (z0 - 0.0060, 0.00062)], CERAMIC, x=x, sides=10),
            bevelled('lc-nose', (0.0045, 0.0045, 0.0085), (x, 0, z0 - 0.0068), WHITE, 0.0004, 1),
            bevelled('lc-body', (0.0054, 0.0062, 0.0165), (x, 0.0003, z0 - 0.0192), WHITE, 0.0007),
            sloped_bar('lc-latch', (0.0030, 0.0008, 0.0135), (x, -0.0041, z0 - 0.0128), 11, WHITE),
            sloped_bar('lc-trigger', (0.0044, 0.0009, 0.0080), (x, -0.0049, z0 - 0.0220), -13, WHITE),
            lathe('lc-collar', [(z0 - 0.0270, 0.0026), (z0 - 0.0305, 0.0024)], STEEL, x=x),
        ]
    parts.append(bevelled('lc-duplex-clip', (0.0120, 0.0076, 0.0062), (0, 0.0004, z0 - 0.0232), PALE, 0.0009))
    return parts


def build_lc():
    clear_scene()
    obj = join(lc_duplex_parts(), 'lc-duplex-connector')
    add_material(obj, 'lc-housing', WHITE)
    export_glb(obj, 'boot-lc.glb')


# SFP/SFP+/SFP28 share one mechanical envelope. SFF-8432 R5.2a:
# https://members.snia.org/document/dl/25892 — 13.55±0.25 x
# 8.55±0.15mm, with the positive stop at Z=0, 47.50±0.20mm behind it and
# maximum 10mm in front. The full maximum shell is therefore 57.5mm, spanning
# -10..+47.5mm; do not misread 47.5mm as the complete module length.
ZINC, DARK = (0.50, 0.51, 0.53), (0.03, 0.03, 0.035)


def sfp_module_parts(front, bail_rgb=None):
    """Die-cast SFP shell: body in the cage, slightly narrower nose in front of the stop, optional coloured bail latch."""
    parts = [bevelled('sfp-shell', (0.01355, 0.00855, 0.0475), (0, 0, 0.02375), ZINC, 0.0004, 1),
             bevelled('sfp-nose', (0.0132, 0.0083, front), (0, 0, -front / 2), ZINC, 0.0007),
             bevelled('sfp-seam', (0.01345, 0.0003, front * 0.8), (0, -0.0020, -front * 0.45), DARK, 0)]
    if bail_rgb:
        for side in (-1, 1):
            parts.append(bevelled('sfp-bail-arm', (0.0009, 0.0012, 0.0075), (side * 0.0063, 0.0036, -front + 0.0030), bail_rgb, 0.0003, 1))
        parts.append(bevelled('sfp-bail-grip', (0.0132, 0.0014, 0.0022), (0, 0.0036, -front - 0.0008), bail_rgb, 0.0005, 1))
    return parts


def build_sfp_lc():
    clear_scene()
    # Representative optical module uses 9mm front protrusion (56.5mm total),
    # while remaining inside SFF-8432's 10mm maximum. The LC plug in it is its own instance (boot-lc.glb).
    sockets = [bevelled('sfp-lc-socket', (0.0050, 0.0060, 0.0003), (side * 0.003125, -0.0002, -0.0090), DARK, 0) for side in (-1, 1)]
    obj = join(sfp_module_parts(0.009, (0.05, 0.05, 0.055)) + sockets, 'sfp-lc-termination')
    add_material(obj, 'sfp-lc-neutral', WHITE)
    export_glb(obj, 'connector-sfp-lc.glb')


def build_sfp_dac():
    """SFP-family DAC/AOC head at the SFF-8432 maximum envelope: die-cast shell, moulded rear block and pull tab.
    The strain relief is swept along the cable at run time, so SFP, QSFP DAC and AOC share head geometry
    without baking a false one-size cable diameter.
    """
    clear_scene()
    parts = [bevelled('sfp-dac-shell', (0.01355, 0.00855, 0.0475), (0, 0, 0.02375), ZINC, 0.0004, 1),
             bevelled('sfp-dac-head', (0.0133, 0.0084, 0.0100), (0, 0, -0.0050), (0.10, 0.10, 0.11), 0.0014, 3),
             bevelled('sfp-dac-label', (0.0080, 0.0003, 0.0040), (0, -0.0042, -0.0056), (0.36, 0.36, 0.35), 0)]
    obj = join(parts, 'sfp-dac-module')
    add_material(obj, 'sfp-dac-neutral', WHITE)
    export_glb(obj, 'connector-sfp-dac.glb')


def qsfp_module_parts(nose_rgb):
    """QSFP+/QSFP28: SFF-8661 max 18.4 x 13.5 x 72.4 mm; the 8.5 mm body slides in the cage, only the nose uses the full height.

    Source: https://members.snia.org/document/dl/25959 . The cage-datum
    split is a placement cue; total module length remains the verified max.
    """
    return [bevelled('qsfp-shell', (0.01835, 0.0085, 0.0589), (0, 0, 0.02945), ZINC, 0.0005, 1),
            bevelled('qsfp-nose', (0.0184, 0.0135, 0.0135), (0, 0, -0.00675), nose_rgb, 0.0016, 3),
            bevelled('qsfp-step', (0.0120, 0.0003, 0.0050), (0, -0.0067, -0.0070), (0.36, 0.36, 0.35), 0)]


def build_qsfp_dac():
    clear_scene()
    obj = join(qsfp_module_parts((0.10, 0.10, 0.11)), 'qsfp-dac-module')
    add_material(obj, 'qsfp-dac-neutral', WHITE)
    export_glb(obj, 'connector-qsfp-dac.glb')


def build_qsfp_optical(interface):
    """MSA-sized QSFP optical head; its MPO plug is modelled seated, an LC plug is its own instance (boot-lc.glb). The outer 18.4 x 13.5 mm envelope is verified by SFF-8661:
    https://members.snia.org/document/dl/25959 ; the MPO plug body (12.4 x 7.6 mm) is an authored cue."""
    clear_scene()
    parts = qsfp_module_parts(ZINC)
    if interface == 'lc':
        parts += [bevelled('qsfp-lc-socket', (0.0050, 0.0060, 0.0003), (side * 0.003125, 0, -0.0135), DARK, 0) for side in (-1, 1)]
    else:
        parts += [bevelled('mpo-body', (0.0124, 0.0076, 0.0170), (0, 0, -0.0215), (0.05, 0.05, 0.055), 0.0010),
                  bevelled('mpo-sleeve', (0.0136, 0.0088, 0.0070), (0, 0, -0.0230), (0.09, 0.09, 0.10), 0.0012),
                  bevelled('mpo-tail', (0.0090, 0.0068, 0.0040), (0, 0, -0.0315), DARK, 0.0010)]
    obj = join(parts, f'qsfp-{interface}-termination')
    add_material(obj, f'qsfp-{interface}-neutral', WHITE)
    export_glb(obj, f'connector-qsfp-{interface}.glb')


def build_sfp_rj45():
    """Coherent FCLF8522P2BTL copper SFP, authored from its drawing.

    Overall K=70.20mm, positive-stop-to-rear S=47.50mm, nose X=22.70mm;
    the nose grows to E=14.80mm around the 8P8C interface rather than reusing
    the optical shell or loose RJ45 plug. Source:
    https://www.coherent.com/resources/datasheet/networking/optical-transceivers/sfp/fclf852xp2btl-transceiver-ds.pdf
    """
    clear_scene()
    parts = [bevelled('copper-sfp-rear', (0.01355, 0.00855, 0.0475), (0, 0, 0.02375), ZINC, 0.0004, 1),
             bevelled('copper-sfp-nose', (0.0148, 0.0133, 0.0227), (0, 0, -0.01135), ZINC, 0.0009),
             bevelled('copper-sfp-mouth', (0.0122, 0.0100, 0.0004), (0, 0, -0.0225), DARK, 0)]
    obj = join(parts, 'coherent-fclf8522p2btl-envelope')
    add_material(obj, 'copper-sfp-neutral', WHITE)
    export_glb(obj, 'connector-sfp-rj45.glb')


def build_jack_rj45():
    """Front opening of an RJ45 jack behind a drawn faceplate (11.9 x 9.2 mm): shield lip, latch notch at the bottom, eight sprung
    contacts from the roof. Mouth at Z=0, body towards -Z, +Y up."""
    clear_scene()
    W, H, D, SHIELD, WALL, GOLD = 0.0119, 0.0092, 0.0118, (0.42, 0.43, 0.45), (0.045, 0.046, 0.05), (0.62, 0.36, 0.05)
    parts = [bevelled('jack-back', (W, H, 0.0004), (0, 0, -D), (0.012, 0.012, 0.014), 0),
             bevelled('jack-roof', (W, 0.0004, D), (0, H / 2 - 0.0002, -D / 2), WALL, 0),
             bevelled('jack-floor', (W, 0.0004, D), (0, -H / 2 + 0.0002, -D / 2), (0.02, 0.02, 0.023), 0)]
    for side in (-1, 1):
        parts.append(bevelled('jack-wall', (0.0004, H, D), (side * (W / 2 - 0.0002), 0, -D / 2), SHIELD, 0))
        parts.append(bevelled('jack-ledge', (0.0028, 0.0021, D - 0.0012), (side * (W / 2 - 0.0014), -H / 2 + 0.00105, -D / 2 - 0.0006), WALL, 0.0003, 1))
        parts.append(bevelled('jack-lip', (0.0005, H + 0.0008, 0.0008), (side * (W / 2 + 0.0001), 0, 0), SHIELD, 0.0002, 1))
        parts.append(bevelled('jack-lip', (W + 0.0006, 0.0005, 0.0008), (0, side * (H / 2 + 0.0001), 0), SHIELD, 0.0002, 1))
    for i in range(8):
        parts.append(sloped_bar('jack-contact', (0.0005, 0.0004, 0.0080), ((i - 3.5) * 0.00102, H / 2 - 0.0021, -0.0068), 14, GOLD, 0))
    obj = join(parts, 'jack-rj45')
    add_material(obj, 'jack-rj45', WHITE)
    export_glb(obj, 'jack-rj45.glb')


def build_jack_lc():
    """LC duplex adapter in a patch panel (12.8 x 9.4 mm): moulded blue flange with two square ports and their ceramic sleeves."""
    clear_scene()
    BLUE, DEEP = (0.03, 0.13, 0.42), (0.008, 0.012, 0.03)
    W, H, PORT_W, PORT_H, OUT = 0.0128, 0.0094, 0.0050, 0.0062, 0.0014
    web = 0.00625 - PORT_W
    side_w = (W - 2 * PORT_W - web) / 2
    parts = [bevelled('adapter-back', (W, H, 0.0004), (0, 0, -0.0100), DEEP, 0)]
    for x, w in ((0, web), (-(W - side_w) / 2, side_w), ((W - side_w) / 2, side_w)):
        parts.append(bevelled('adapter-post', (w, H, 0.0112), (x, 0, OUT - 0.0056), BLUE, 0.0003, 1))
    for side in (-1, 1):
        t = (H - PORT_H) / 2
        parts.append(bevelled('adapter-rail', (W, t, 0.0112), (0, side * (H - t) / 2, OUT - 0.0056), BLUE, 0.0003, 1))
        parts.append(lathe('adapter-sleeve', [(-0.0100, 0.0012), (-0.0025, 0.0012), (-0.0025, 0.0007), (-0.0060, 0.0007)], (0.80, 0.80, 0.76), x=side * 0.003125, sides=12))
        parts.append(bevelled('adapter-key', (0.0016, 0.0007, 0.0100), (side * 0.003125, PORT_H / 2 + 0.0002, -0.0045), DEEP, 0))
    obj = join(parts, 'jack-lc')
    add_material(obj, 'jack-lc', WHITE)
    export_glb(obj, 'jack-lc.glb')


def build_iec_plug(kind):
    """Moulded IEC 60320 line connector, tinted with the cord colour: C13 (24.0 x 15.8 mm shroud, two chamfered corners) or C19
    (rectangular, larger). Shroud nose at Z=0, cord towards -Z; the ribbed cord guard is swept along the cord at run time.
    Grip body dimensions are authored from photographs, not from a drawing."""
    clear_scene()
    big = kind == 'c19'
    w, h, seat, grip = (0.0300, 0.0205, 0.0190, 0.030) if big else (0.0240, 0.0158, 0.0165, 0.026)
    shroud = bevelled('iec-shroud', (w, h, seat), (0, 0, -seat / 2), WHITE, 0.0007)
    parts = [shroud]
    slots = ((-0.0065, 0.0), (0.0065, 0.0), (0.0, 0.0)) if big else ((-0.0070, -0.0018), (0.0070, -0.0018), (0.0, 0.0022))
    for x, y in slots:
        parts.append(bevelled('iec-slot', ((0.0072, 0.0026, 0.0003) if big else (0.0026, 0.0056, 0.0003)), (x, y, 0.0001), DARK, 0))
    parts.append(bevelled('iec-grip', (w + 0.0030, h + 0.0040, grip * 0.62), (0, 0, -seat - grip * 0.31), WHITE, 0.0032, 4))
    parts.append(bevelled('iec-shoulder', (w * 0.80, h + 0.0010, grip * 0.40), (0, 0, -seat - grip * 0.76), WHITE, 0.0036, 4))
    for side in (-1, 1):
        for k in range(4):
            parts.append(bevelled('iec-rib', (0.0010, h * 0.62, 0.0014), (side * (w / 2 + 0.0017), 0, -seat - 0.0040 - k * 0.0029), WHITE, 0.0004, 1))
    parts.append(lathe('iec-neck', [(-seat - grip * 0.94, h * 0.44), (-seat - grip, h * 0.38)], WHITE))
    obj = join(parts, f'iec-{kind}-plug')
    add_material(obj, f'iec-{kind}-plug', WHITE)
    export_glb(obj, f'connector-iec-{kind}.glb')


# ─── Mains outlets and plugs by national standard ───────────────────────────────────────────────────────────────────────
# Outlet tiles: 50 mm wide (the front of a 52 mm vertical rack PDU), face at Z=0, recess towards -Z. A side-exit plug leaves
# along +Y. Plugs: origin on the outlet's face, pins towards +Z, body towards -Z, side cord exit at +Y.
# Dimensioned from en.wikipedia.org/wiki/AC_power_plugs_and_sockets: CEE 7/7 pins 4.8 x 19 mm, 19 mm apart, 17.5 mm recess
# (CEE 7/3); AS/NZS 3112 pins 6.35 x 1.63 mm at 30 degrees, 7.92 mm from the centre, earth 10.31 mm below it. BS 1363 and
# NEMA 5-15 pin sizes come from general knowledge of those standards and every plug body, bevel and rib is an authored cue.
PLUG_BLACK, OUTLET_BODY, BRASS, HOLE = (0.022, 0.022, 0.024), (0.200, 0.215, 0.240), (0.60, 0.58, 0.52), (0.004, 0.004, 0.004)


SOCKET_WHITE = (0.52, 0.52, 0.50)


def cut(obj, tool):
    mod = obj.modifiers.new('cut', 'BOOLEAN')
    mod.operation, mod.object, mod.solver = 'DIFFERENCE', tool, 'EXACT'
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(tool, do_unlink=True)
    return obj


def outlet_tile(height, hole=None):
    """Front plate of one PDU outlet, optionally with a cut-out tool."""
    plate = cube_at('outlet-tile', 0.050, height - 0.0008, 0.0020, 0, 0, -0.0010)
    if hole:
        plate = cut(plate, hole)
    return paint_vc(plate, OUTLET_BODY)


def build_outlet_cee7():
    """CEE 7/3 (Type F, Schuko): 39 mm round recess, two pin holes, two earth clips; turned 45 degrees in its square tile, as on
    rack PDUs, so angled plugs do not cover each other: the cord leaves towards the (+X, +Y) corner."""
    clear_scene()
    bpy.ops.mesh.primitive_cylinder_add(vertices=40, radius=0.0197, depth=0.02)
    parts = [outlet_tile(0.050, bpy.context.object),
             lathe('cup', [(-0.0002, 0.0212), (0.0006, 0.0208), (0.0006, 0.0200), (-0.0004, 0.0197), (-0.0175, 0.0192), (-0.0176, 0.0001)], SOCKET_WHITE, sides=40, open_front=True)]
    for side in (-1, 1):
        parts.append(lathe('pin-hole', [(-0.0174, 0.0029), (-0.0171, 0.0029)], HOLE, x=side * 0.0095, sides=18))
        parts.append(bevelled('earth-clip', (0.0042, 0.0012, 0.0150), (0, side * 0.0187, -0.0086), BRASS, 0.0003, 1))
        parts.append(bevelled('guide-rib', (0.0022, 0.0050, 0.0165), (side * 0.0180, 0, -0.0090), OUTLET_BODY, 0.0004, 1))
    parts.append(lathe('centre-screw', [(-0.0174, 0.0024), (-0.0166, 0.0020)], BRASS, sides=14))
    bpy.ops.object.select_all(action='DESELECT')
    for part in parts[2:]:
        part.rotation_euler = (0, 0, math.radians(-45))
        part.select_set(True)
    bpy.context.view_layer.objects.active = parts[2]
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    obj = join(parts, 'outlet-cee7')
    add_material(obj, 'outlet-cee7', WHITE)
    export_glb(obj, 'outlet-cee7.glb')


def build_plug_cee7():
    """CEE 7/7 angled plug (Europe, Indonesia, Korea): round contour body, cord leaving sideways."""
    clear_scene()
    parts = [lathe('plug-insert', [(0.0168, 0.0178), (0.0172, 0.0172), (0.0172, 0.0001)], PLUG_BLACK, sides=36),
             lathe('plug-barrel', [(0.0172, 0.0172), (0.0160, 0.0184), (0.0, 0.0186), (-0.0100, 0.0186), (-0.0126, 0.0166), (-0.0130, 0.0120), (-0.0130, 0.0001)], PLUG_BLACK, sides=36),
             bevelled('plug-shoulder', (0.0240, 0.0200, 0.0125), (0, 0.0150, -0.0064), PLUG_BLACK, 0.0040, 4),
             bevelled('plug-neck', (0.0150, 0.0130, 0.0115), (0, 0.0250, -0.0064), PLUG_BLACK, 0.0036, 4)]
    for side in (-1, 1):
        parts.append(lathe('pin', [(0.0170, 0.0024), (0.0345, 0.0024), (0.0360, 0.0014)], BRASS, x=side * 0.0095, sides=14))
        parts.append(bevelled('earth-strip', (0.0044, 0.0008, 0.0140), (0, side * 0.0183, 0.0092), BRASS, 0.0002, 1))
    obj = join(parts, 'plug-cee7')
    add_material(obj, 'plug-cee7', WHITE)
    export_glb(obj, 'plug-cee7.glb')


def build_outlet_bs1363():
    """BS 1363 (Type G): flat face with three shuttered slots, earth away from the cord exit (+Y)."""
    clear_scene()
    parts = [outlet_tile(0.050), bevelled('face', (0.0460, 0.0460, 0.0016), (0, 0, 0.0004), SOCKET_WHITE, 0.0006, 2),
             bevelled('slot-e', (0.0044, 0.0084, 0.0004), (0, -0.0141, 0.0011), HOLE, 0)]
    for side in (-1, 1):
        parts.append(bevelled('slot', (0.0068, 0.0044, 0.0004), (side * 0.0111, 0.0081, 0.0011), HOLE, 0))
    obj = join(parts, 'outlet-bs1363')
    add_material(obj, 'outlet-bs1363', WHITE)
    export_glb(obj, 'outlet-bs1363.glb')


def build_plug_bs1363():
    """BS 1363 plug: squarish fused body lying on the face, cord out of the side opposite the earth pin."""
    clear_scene()
    parts = [bevelled('plug-base', (0.0450, 0.0450, 0.0110), (0, 0, -0.0060), PLUG_BLACK, 0.0040, 4),
             bevelled('plug-crown', (0.0330, 0.0400, 0.0090), (0, 0.0020, -0.0130), PLUG_BLACK, 0.0044, 4),
             bevelled('fuse-door', (0.0100, 0.0180, 0.0004), (0, -0.0050, -0.0003), (0.35, 0.05, 0.03), 0),
             bevelled('plug-neck', (0.0140, 0.0080, 0.0110), (0, 0.0250, -0.0085), PLUG_BLACK, 0.0036, 4),
             bevelled('pin-e', (0.0040, 0.0080, 0.0220), (0, -0.0141, 0.0110), BRASS, 0.0006, 1)]
    for side in (-1, 1):
        parts.append(bevelled('pin', (0.00635, 0.0040, 0.0177), (side * 0.0111, 0.0081, 0.0088), BRASS, 0.0006, 1))
    obj = join(parts, 'plug-bs1363')
    add_material(obj, 'plug-bs1363', WHITE)
    export_glb(obj, 'plug-bs1363.glb')


def build_outlet_nema5():
    """NEMA 5-15R (Type B): two blade slots and a round-bottomed earth hole."""
    clear_scene()
    parts = [outlet_tile(0.038), bevelled('face', (0.0340, 0.0290, 0.0016), (0, 0, 0.0004), SOCKET_WHITE, 0.0050, 4),
             lathe('hole-e', [(0.0010, 0.0027), (0.0013, 0.0027)], HOLE, y=-0.0080, sides=18)]
    for side, h in ((-1, 0.0082), (1, 0.0068)):
        parts.append(bevelled('slot', (0.0019, h, 0.0004), (side * 0.00635, 0.0039, 0.0011), HOLE, 0))
    obj = join(parts, 'outlet-nema5')
    add_material(obj, 'outlet-nema5', WHITE)
    export_glb(obj, 'outlet-nema5.glb')


def straight_body(w, h, length):
    """Moulded in-line plug body tapering to the cord, ribbed grips."""
    parts = [bevelled('plug-body', (w, h, length * 0.62), (0, 0, -length * 0.31), PLUG_BLACK, 0.0040, 4),
             bevelled('plug-waist', (w * 0.68, h * 0.72, length * 0.44), (0, 0, -length * 0.74), PLUG_BLACK, 0.0038, 4),
             lathe('plug-neck', [(-length * 0.93, 0.0064), (-length, 0.0058)], PLUG_BLACK)]
    for side in (-1, 1):
        for k in range(4):
            parts.append(bevelled('grip', (0.0010, h * 0.6, 0.0013), (side * w / 2, 0, -length * 0.16 - k * 0.0030), PLUG_BLACK, 0.0004, 1))
    return parts


def build_plug_nema5():
    clear_scene()
    parts = [*straight_body(0.0260, 0.0250, 0.032), lathe('pin-e', [(0.0, 0.0024), (0.0200, 0.0024), (0.0215, 0.0012)], BRASS, y=-0.0080, sides=14)]
    for side in (-1, 1):
        parts.append(bevelled('blade', (0.0015, 0.0063, 0.0170), (side * 0.00635, 0.0039, 0.0085), BRASS, 0.0003, 1))
    obj = join(parts, 'plug-nema5')
    add_material(obj, 'plug-nema5', WHITE)
    export_glb(obj, 'plug-nema5.glb')


def as3112_pins(length, z, rgb, grow=0.0):
    out = []
    for side in (-1, 1):
        pin = cube_at('pin', 0.00163 + grow, 0.00635 + grow, length, 0, 0, 0)
        pin.rotation_euler = (0, 0, math.radians(side * 30))
        pin.location = (side * 0.00792 * math.cos(math.radians(30)), 0.00792 * math.sin(math.radians(30)), z)
        bpy.context.view_layer.objects.active = pin
        bpy.ops.object.select_all(action='DESELECT')
        pin.select_set(True)
        bpy.ops.object.transform_apply(location=True, rotation=True)
        out.append(paint_vc(pin, rgb))
    out.append(bevelled('pin-e', (0.00163 + grow, 0.00635 + grow, length), (0, -0.01031, z), rgb, 0))
    return out


def build_outlet_as3112():
    """AS/NZS 3112 (Type I, also fits the Chinese GB 2099 10 A plug)."""
    clear_scene()
    parts = [outlet_tile(0.045), bevelled('face', (0.0400, 0.0400, 0.0016), (0, 0, 0.0004), SOCKET_WHITE, 0.0010, 2), *as3112_pins(0.0004, 0.0011, HOLE, 0.0005)]
    obj = join(parts, 'outlet-as3112')
    add_material(obj, 'outlet-as3112', WHITE)
    export_glb(obj, 'outlet-as3112.glb')


def build_plug_as3112():
    clear_scene()
    obj = join([*straight_body(0.0330, 0.0320, 0.034), *as3112_pins(0.0171, 0.0085, BRASS)], 'plug-as3112')
    add_material(obj, 'plug-as3112', WHITE)
    export_glb(obj, 'plug-as3112.glb')


def build_battery_plug():
    """Right-angle battery power connector (Amphenol style, lock button): origin on the panel, socket side towards +Z, cable
    leaving along +Y. White = tinted by the viewer (orange positive, black negative)."""
    clear_scene()
    DARK_RING = (0.05, 0.05, 0.055)
    parts = [lathe('collar', [(0.0, 0.0118), (-0.0040, 0.0118), (-0.0050, 0.0106), (-0.0200, 0.0106), (-0.0225, 0.0088), (-0.0232, 0.0001)], WHITE, sides=28),
             lathe('lock-button', [(-0.0228, 0.0046), (-0.0246, 0.0042), (-0.0250, 0.0001)], DARK_RING, sides=20),
             bevelled('elbow', (0.0180, 0.0170, 0.0170), (0, 0.0080, -0.0125), WHITE, 0.0046, 4),
             bevelled('lock-tab', (0.0070, 0.0100, 0.0026), (0, 0.0100, -0.0218), WHITE, 0.0010, 2)]
    # sleeve and gland nut along +Y
    gland = lathe('gland', [(0.0150, 0.0078), (0.0230, 0.0078), (0.0236, 0.0092), (0.0310, 0.0092), (0.0325, 0.0076), (0.0360, 0.0066)], WHITE, sides=20)
    gland.rotation_euler = (math.radians(-90), 0, 0)
    gland.location = (0, 0, -0.0125)
    bpy.ops.object.select_all(action='DESELECT')
    gland.select_set(True)
    bpy.context.view_layer.objects.active = gland
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=False)
    parts.append(gland)
    obj = join(parts, 'plug-battery')
    add_material(obj, 'plug-battery', WHITE)
    export_glb(obj, 'plug-battery.glb')


def build_adapter_wall():
    """Plug-top AC adapter of a desk unit, 44 x 78 x 36 mm (UNVERIFIED: no vendor publishes theirs): origin on the outlet's face,
    pins towards +Z, body standing out to -Z, thin DC cord leaving along +Y through its strain relief."""
    clear_scene()
    GREY = (0.075, 0.078, 0.085)
    parts = [bevelled('body', (0.0440, 0.0780, 0.0330), (0, 0, -0.0175), PLUG_BLACK, 0.0050, 4),
             bevelled('foot', (0.0400, 0.0740, 0.0030), (0, 0, -0.0008), GREY, 0.0012, 2),
             bevelled('seam', (0.0444, 0.0784, 0.0006), (0, 0, -0.0125), GREY, 0.0002, 1),
             bevelled('label', (0.0300, 0.0420, 0.0003), (0, -0.0060, -0.0341), (0.62, 0.63, 0.62), 0.0001, 1),
             bevelled('lamp', (0.0030, 0.0030, 0.0008), (0, 0.0290, -0.0341), (0.08, 0.75, 0.25), 0.0003, 1)]
    for k in range(5):
        parts.append(bevelled('line', (0.0220, 0.0012, 0.0002), (0, -0.0200 + k * 0.0062, -0.03435), (0.10, 0.10, 0.11), 0, 1))
    for side in (-1, 1):
        for k in range(6):
            parts.append(bevelled('grip', (0.0008, 0.0020, 0.0180), (side * 0.0221, -0.0140 + k * 0.0050, -0.0220), GREY, 0.0003, 1))
    relief = lathe('relief', [(0.0385, 0.0052), (0.0400, 0.0046), (0.0420, 0.0030), (0.0432, 0.0036), (0.0446, 0.0029), (0.0458, 0.0034), (0.0472, 0.0027), (0.0500, 0.0023)], PLUG_BLACK, sides=16)
    relief.rotation_euler = (math.radians(-90), 0, 0)
    relief.location = (0, 0, -0.0175)
    bpy.ops.object.select_all(action='DESELECT')
    relief.select_set(True)
    bpy.context.view_layer.objects.active = relief
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=False)
    parts.append(relief)
    obj = join(parts, 'adapter-wall')
    add_material(obj, 'adapter-wall', WHITE)
    export_glb(obj, 'adapter-wall.glb')


TINNED = (0.62, 0.61, 0.57)
SHRINK = (0.030, 0.030, 0.033)


def _tongue(name, width, length, holes, dia, thick=0.0016, fork=False, y0=0.0):
    """Flat palm of a lug in the XY plane, back face at z = 0 (against the terminal), with its bolt holes; +Y towards the barrel."""
    half, n = width / 2, 14
    outline = [(half * math.cos(a), y0 - half * math.sin(a)) for a in (math.pi - math.pi * k / n for k in range(n + 1))]
    outline = [(-x, y) for x, y in outline][::-1] + [(half, length), (-half, length)]
    if fork:
        gap = dia / 2
        outline = [(-half, y0 - half), (-gap, y0 - half), (-gap, y0), *[(-gap * math.cos(math.pi * k / 10), y0 + gap * math.sin(math.pi * k / 10)) for k in range(1, 10)], (gap, y0), (gap, y0 - half), (half, y0 - half), (half, length), (-half, length)]
        holes = []
    bm = bmesh.new()
    loops = [outline] + [[(x + dia / 2 * math.cos(2 * math.pi * k / 18), y + dia / 2 * math.sin(2 * math.pi * k / 18)) for k in range(18)] for x, y in holes]
    edges = []
    for loop in loops:
        vs = [bm.verts.new((x, y, 0)) for x, y in loop]
        edges += [bm.edges.new((vs[k], vs[(k + 1) % len(vs)])) for k in range(len(vs))]
    bmesh.ops.triangle_fill(bm, edges=edges, use_beauty=True)
    ext = bmesh.ops.extrude_face_region(bm, geom=list(bm.faces))
    bmesh.ops.translate(bm, vec=(0, 0, -thick), verts=[g for g in ext['geom'] if isinstance(g, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return paint_vc(obj, TINNED)


def _along_y(obj, z):
    """A lathe made along Z, laid along +Y at depth z."""
    obj.rotation_euler = (math.radians(-90), 0, 0)
    obj.location = (0, 0, z)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=False)
    return obj


def _screw(name, x, y, r, z=-0.0016):
    """Hex bolt head and washer on a lug."""
    head = lathe(name, [(z, r * 1.55), (z - 0.0009, r * 1.55), (z - 0.0009, r * 1.12), (z - r * 0.95, r * 1.12), (z - r * 0.95, 0.0001)], (0.50, 0.50, 0.52), sides=18)
    head.location = (x, y, 0)
    return head


def _lug(filename, parts):
    obj = join(parts, filename)
    add_material(obj, filename, WHITE)
    export_glb(obj, f'{filename}.glb')


def build_ferrule():
    """Wire-end ferrule with a plastic collar on a 10 mm2 lead, as a box clamp takes a fine-stranded conductor (DIN 46228-4: red for
    10 mm2). Origin at the mouth of the clamp, pin along +Z into it, cable leaving along -Z at z = -0.007. Collar diameter UNVERIFIED."""
    clear_scene()
    _lug('ferrule', [lathe('pin', [(0.0120, 0.0017), (0.0118, 0.0021), (-0.0005, 0.0023)], TINNED, sides=18),
                     lathe('collar', [(0.0, 0.0024), (-0.0006, 0.0030), (-0.0060, 0.0036), (-0.0080, 0.0040), (-0.0088, 0.0036)], (0.62, 0.035, 0.03), sides=20)])


def build_mcb_bridge():
    """Bridge over four 13 mm breaker poles in parallel (200 A) with an M8 stud for a ring lug (CBI QY data sheet: "bridge terminal").
    Origin on top of the breakers in the middle of the four, +Z down into them, +Y to the front. Plate UNVERIFIED."""
    clear_scene()
    parts = [bevelled('plate', (0.0500, 0.0190, 0.0030), (0, 0.0010, -0.0015), TINNED, 0.0005, 1)]
    parts += [bevelled('tongue', (0.0070, 0.0070, 0.0100), (0.013 * (k - 1.5), 0, 0.0050), TINNED, 0, 1) for k in range(4)]
    obj = join(parts, 'mcb-bridge')
    add_material(obj, 'mcb-bridge', WHITE)
    export_glb(obj, 'mcb-bridge.glb')


def build_mcb_lever():
    """Handle of a breaker, on its own so the app can throw it. Origin on its axis in the face of the breaker, +Z into the panel, paddle
    along -Z, thrown about X. White, as CBI's QY of the usual delays has it; the app tints and scales it for other makes. Shape UNVERIFIED."""
    clear_scene()
    parts = [bevelled('hub', (0.0064, 0.0090, 0.0040), (0, 0, -0.0004), WHITE, 0.0016, 2),
             bevelled('paddle', (0.0064, 0.0046, 0.0120), (0, 0, -0.0060), WHITE, 0.0012, 2)]
    parts += [bevelled('grip', (0.0052, 0.0004, 0.0006), (0, s * 0.0024, -0.0070 - 0.0016 * k), (0.70, 0.70, 0.70), 0, 1) for s in (-1, 1) for k in range(3)]
    obj = join(parts, 'mcb-lever')
    add_material(obj, 'mcb-lever', WHITE)
    export_glb(obj, 'mcb-lever.glb')


def build_lug_ring():
    """One-hole OT (ring) terminal, M6, as the input of a DCDU-12B takes. Origin on the stud, +Z into the panel, cable leaving along
    +Y at y = 0.040. Palm width and barrel UNVERIFIED."""
    clear_scene()
    y = 0.014
    barrel = _along_y(lathe('barrel', [(y - 0.003, 0.0036), (y, 0.0060), (y + 0.012, 0.0060)], TINNED, sides=20), -0.0060)
    sleeve = _along_y(lathe('sleeve', [(y + 0.009, 0.0064), (y + 0.0094, 0.0070), (y + 0.025, 0.0073), (y + 0.026, 0.0062)], SHRINK, sides=20), -0.0060)
    _lug('lug-ring', [_tongue('palm', 0.0150, y, [(0, 0)], 0.0064, 0.0020), barrel, sleeve, _screw('nut', 0, 0, 0.0038, -0.0020)])


def _small_barrel(y, z):
    return [_along_y(lathe('barrel', [(y - 0.002, 0.0018), (y, 0.0031), (y + 0.008, 0.0031)], TINNED, sides=16), z),
            _along_y(lathe('sleeve', [(y + 0.005, 0.0033), (y + 0.0053, 0.0037), (y + 0.018, 0.0038), (y + 0.019, 0.0032)], SHRINK, sides=16), z)]


def build_lug_ring_small():
    """Ring terminal on a supply's screw (No. 6 / M4), 10 mm2 and thinner. Cable leaves along +Y at y = 0.028. UNVERIFIED barrel."""
    clear_scene()
    _lug('lug-ring-small', [_tongue('palm', 0.0085, 0.009, [(0, 0)], 0.0043, 0.0011), *_small_barrel(0.009, -0.0031), _screw('screw', 0, 0, 0.0024, -0.0011)])


def build_lug_fork():
    """Fork terminal under an M3 clamp screw (Cisco PWR-C1-715WDC). Cable leaves along +Y at y = 0.028. UNVERIFIED barrel."""
    clear_scene()
    _lug('lug-fork', [_tongue('palm', 0.0066, 0.009, [], 0.0033, 0.0009, fork=True), *_small_barrel(0.009, -0.0031), _screw('screw', 0, 0, 0.0021, -0.0009)])


def _out(objs, y):
    """Turns barrels made along +Y so that they stand off the terminal instead: a right-angle lug, the cable leaving along -Z."""
    for obj in objs:
        obj.rotation_euler = (math.radians(-90), 0, 0)
        obj.location = (0, y, 0)
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=False)
    return objs


def build_lug_ring_90():
    """Right-angle ring terminal: eye flat on the panel, barrel straight out of it at y = 0.010; cable leaves along -Z at z = -0.022."""
    clear_scene()
    _lug('lug-ring-90', [_tongue('palm', 0.0085, 0.0125, [(0, 0)], 0.0043, 0.0011), *_out(_small_barrel(0.003, 0), 0.0100), _screw('screw', 0, 0, 0.0024, -0.0011)])


def build_lug_two_hole_90():
    """Right-angle two-hole lug, 1/4 in holes on 5/8 in centres: barrel straight out of the terminal at y = 0.020; cable leaves along -Z at z = -0.022."""
    clear_scene()
    pitch = 0.015875
    _lug('lug-two-hole-90', [_tongue('palm', 0.0118, 0.0235, [(0, -pitch / 2), (0, pitch / 2)], 0.0067, 0.0016, y0=-pitch / 2), *_out(_small_barrel(0.003, 0), 0.0195),
                             _screw('bolt-a', 0, -pitch / 2, 0.0036, -0.0016), _screw('bolt-b', 0, pitch / 2, 0.0036, -0.0016)])


def _two_pole(filename, w, h, body, nose, shade, latch):
    """Two-pole cable plug: origin on the socket's face, contacts towards +Z, both leads leaving along -Z at x = +-w/4."""
    clear_scene()
    parts = [bevelled('nose', (w * 0.86, h * 0.80, nose), (0, 0, nose / 2), shade, 0.0006, 1),
             bevelled('body', (w, h, body), (0, 0, -body / 2), shade, 0.0014, 3),
             bevelled('waist', (w * 0.94, h * 0.90, 0.0050), (0, 0, -body - 0.0020), shade, 0.0012, 2)]
    for side in (-1, 1):
        parts.append(lathe(f'gland{side}', [(-body - 0.004, h * 0.30), (-body - 0.013, h * 0.29), (-body - 0.0145, h * 0.24)], shade, sides=16))
        parts[-1].location = (side * w / 4, 0, 0)
        for k in range(4):
            parts.append(bevelled('grip', (0.0007, h * 0.55, 0.0014), (side * w / 2, 0, -body * 0.30 - k * 0.0032), (0.09, 0.09, 0.10), 0.0002, 1))
    parts.append(bevelled('latch', (w * 0.34, 0.0024, body * 0.72), (0, h / 2 + 0.0008, -body * 0.42), latch, 0.0006, 2))
    parts.append(bevelled('thumb', (w * 0.38, 0.0040, 0.0060), (0, h / 2 + 0.0018, -body * 0.80), latch, 0.0008, 2))
    obj = join(parts, filename)
    add_material(obj, filename, WHITE)
    export_glb(obj, f'{filename}.glb')


def build_plug_epc():
    """Tool-less two-pole plug for the outputs of a DCDU-12B (EPC5 on LOAD0-5, EPC4 on LOAD6-9). Outline UNVERIFIED."""
    _two_pole('plug-epc', 0.0216, 0.0150, 0.0240, 0.0060, (0.050, 0.052, 0.058), (0.10, 0.22, 0.46))


def build_plug_dc_inline():
    """Two-pole plug of a DC supply that takes its cable ready made (Cisco C9K-PWR-1600WDC-R: "DC input connector"). Outline UNVERIFIED."""
    _two_pole('plug-dc-inline', 0.0260, 0.0140, 0.0300, 0.0070, (0.050, 0.050, 0.054), (0.075, 0.075, 0.080))


def build_plug_dc_barrel():
    """5.5 mm DC barrel plug: origin on the jack's face, sleeve towards +Z, cord leaving along -Z."""
    clear_scene()
    parts = [lathe('sleeve', [(0.0095, 0.0014), (0.0095, 0.00275), (-0.0005, 0.00275)], BRASS, sides=18),
             lathe('body', [(0.0, 0.0001), (0.0, 0.0050), (-0.0012, 0.0054), (-0.0150, 0.0054), (-0.0170, 0.0046), (-0.0190, 0.0031), (-0.0202, 0.0036), (-0.0214, 0.0029), (-0.0226, 0.0033), (-0.0238, 0.0026), (-0.0260, 0.0023)], PLUG_BLACK, sides=20)]
    for k in range(8):
        a = math.pi * k / 4
        parts.append(bevelled('rib', (0.0010, 0.0010, 0.0100), (0.0054 * math.cos(a), 0.0054 * math.sin(a), -0.0080), PLUG_BLACK, 0.0003, 1))
    obj = join(parts, 'plug-dc-barrel')
    add_material(obj, 'plug-dc-barrel', WHITE)
    export_glb(obj, 'plug-dc-barrel.glb')


def _panel_text(name, label, x, y, z, size, rgb=(0.72, 0.73, 0.72)):
    bpy.ops.object.text_add(location=(x, y, z), rotation=(math.pi / 2, 0, 0))
    obj = bpy.context.object
    obj.name = name
    obj.data.body, obj.data.size, obj.data.align_x, obj.data.extrude = label, size, 'CENTER', 0.00003
    bpy.ops.object.convert(target='MESH')
    return paint(bpy.context.object, f'{name.split("-")[0]}-silk', rgb)


def build_pylontech_us2000c():
    """48 V 50 Ah LFP rack battery, 442 x 410 x 89 mm (2U). Panel order and terminals follow the front-interface figure of the
    vendor's US2000 manual: earth stud, power switch and start button, SOC LEDs, address switch, console, CAN/RS485, link ports,
    dry contact, two negative (black) and two positive (orange) power terminals. Millimetre offsets are read off that figure."""
    pre = 'pylontech-us2000c'
    _, _, _, f0, r0 = _refresh4_shell(pre, (0.442, 0.410, 0.089), (0.012, 0.012, 0.013), shell=(0.030, 0.031, 0.034))
    f = f0 + 0.001
    painted_cylinder(f'{pre}-earth', 0.0046, 0.004, (-0.205, f - 0.0015, 0.002), f'{pre}-brass', (0.62, 0.45, 0.14), 0.7)
    painted_box(f'{pre}-switch', (0.013, 0.004, 0.019), (-0.184, f - 0.001, 0.014), f'{pre}-rocker', (0.48, 0.08, 0.05))
    key_hook('power', -0.184, f, 0.014, 0.016)
    key_hook('unknown', -0.184, f, -0.024)  # START: wakes the battery modules, which are not simulated apart from the rack
    painted_cylinder(f'{pre}-start', 0.0042, 0.004, (-0.184, f - 0.001, -0.024), f'{pre}-rocker', (0.48, 0.08, 0.05))
    for i in range(8):
        painted_cylinder(f'{pre}-led-{i}', 0.0013, 0.0016, (-0.172 + i * 0.0062, f - 0.0004, -0.024),
                         f'{pre}-led-red' if i == 1 else f'{pre}-led-green', (0.55, 0.03, 0.02) if i == 1 else (0.03, 0.62, 0.12))
    painted_box(f'{pre}-dip', (0.012, 0.002, 0.009), (-0.160, f - 0.0006, -0.002), f'{pre}-rocker', (0.48, 0.08, 0.05))
    switch_socket(pre, f'{pre}-console', f0, 1, -0.132, -0.002, 0.0119, 0.0091, True)
    for x in (-0.103, -0.072):
        for z in (0.0105, -0.0025):
            switch_socket(pre, f'{pre}-comm-{x}-{z}', f0, 1, x, z, 0.0119, 0.0091, True)
    painted_box(f'{pre}-dry', (0.016, 0.006, 0.020), (-0.040, f - 0.002, 0.004), f'{pre}-dry', (0.03, 0.22, 0.45))
    for x, rgb, tag in ((0.037, (0.018, 0.018, 0.020), 'neg'), (0.077, (0.018, 0.018, 0.020), 'neg'), (0.135, (0.72, 0.16, 0.02), 'pos'), (0.176, (0.72, 0.16, 0.02), 'pos')):
        painted_box(f'{pre}-term-{x}', (0.029, 0.004, 0.027), (x, f - 0.0012, -0.010), f'{pre}-term-{tag}', rgb)
        painted_cylinder(f'{pre}-term-ring-{x}', 0.0112, 0.006, (x, f - 0.0024, -0.010), f'{pre}-term-{tag}', rgb)
        painted_cylinder(f'{pre}-term-pin-{x}', 0.0052, 0.0064, (x, f - 0.0024, -0.010), f'{pre}-cavity', (0.006, 0.006, 0.007))
        for sx in (-1, 1):
            for sz in (-1, 1):
                painted_cylinder(f'{pre}-term-screw', 0.0015, 0.0044, (x + sx * 0.0118, f - 0.0014, -0.010 + sz * 0.0108), f'{pre}-screw', (0.55, 0.56, 0.58), 0.6)
        _panel_text(f'{pre}-mark-{x}', '+' if tag == 'pos' else '-', x, f - 0.0004, 0.010, 0.012)
    for x, label in ((-0.132, 'Console'), (-0.103, 'CAN/485'), (-0.072, 'Link 0/1')):
        _panel_text(f'{pre}-t-{label}', label, x, f - 0.0004, -0.0165, 0.0044)
    _panel_text(f'{pre}-warn', "Don't disconnect under load", 0.108, f - 0.0004, -0.036, 0.0056)
    _batch5_finish(pre, 'brands/pylontech/us2000c.glb', -0.6, 0.6)


def build_huawei_dcdu_12b():
    """-48 V DC distribution unit, 442 x 65 x 42 mm: two M6 input studs at the left, ten 30 A outputs, each a breaker over a black
    two-pole cable connector. Envelope, input and outputs from the product sheet; positions are read off product photographs."""
    pre = 'huawei-dcdu-12b'
    _, _, _, f0, r0 = _refresh4_shell(pre, (0.442, 0.065, 0.042), (0.50, 0.51, 0.52), shell=(0.42, 0.43, 0.44))
    f = f0 + 0.001
    painted_box(f'{pre}-input-bed', (0.048, 0.006, 0.026), (-0.187, f - 0.002, -0.003), f'{pre}-black', (0.015, 0.015, 0.017))
    for x, rgb, label in ((-0.198, (0.02, 0.10, 0.45), 'NEG(-)'), (-0.176, (0.012, 0.012, 0.013), 'RTN(+)')):
        painted_cylinder(f'{pre}-stud-{label}', 0.0030, 0.012, (x, f - 0.007, -0.003), f'{pre}-brass', (0.62, 0.45, 0.14), 0.7)
        painted_box(f'{pre}-tag-{label}', (0.016, 0.0010, 0.0040), (x, f - 0.0054, 0.0068), f'{pre}-{label}', rgb)
        _panel_text(f'{pre}-t-{label}', label, x, f - 0.0006, 0.0135, 0.0036, (0.03, 0.03, 0.03))
    for i in range(10):
        x = -0.138 + 0.030 * i
        painted_box(f'{pre}-breaker-{i}', (0.021, 0.006, 0.013), (x, f - 0.002, 0.0085), f'{pre}-black', (0.015, 0.015, 0.017))
        painted_box(f'{pre}-slot-{i}', (0.0088, 0.0004, 0.0098), (x, f - 0.0050, 0.0085), f'{pre}-toggle', (0.05, 0.05, 0.055))  # the handle in it is the app's (mcb-lever)
        painted_box(f'{pre}-connector-{i}', (0.023, 0.016, 0.0155), (x, f - 0.007, -0.0085), f'{pre}-black', (0.015, 0.015, 0.017))
        for sx in (-1, 1):
            painted_cylinder(f'{pre}-gland-{i}-{sx}', 0.0050, 0.002, (x + sx * 0.0054, f - 0.0158, -0.0085), f'{pre}-toggle', (0.05, 0.05, 0.055))
        _panel_text(f'{pre}-t-load{i}', f'LOAD{i}', x, f - 0.0006, 0.0168, 0.0032, (0.03, 0.03, 0.03))
    _batch5_finish(pre, 'brands/huawei/dcdu-12b.glb', -0.6, 0.6)


def build_outlet_iec(kind):
    """IEC 60320 rack-PDU outlet: C13 (keyed shroud, three upright slots) or C19 (rectangular shroud, three flat slots)."""
    clear_scene()
    big = kind == 'c19'
    w, h, pitch = (0.0304, 0.0210, 0.040) if big else (0.0246, 0.0162, 0.032)
    DEEP = (0.020, 0.020, 0.023)
    parts = [outlet_tile(pitch, cube_at('tool', w, h, 0.02)),
             bevelled('floor', (w, h, 0.0006), (0, 0, -0.0168), DEEP, 0),
             bevelled('core', (w - 0.0075, h - 0.0066, 0.0160), (0, 0, -0.0092), (0.040, 0.041, 0.045), 0.0006, 1)]
    for side in (-1, 1):
        parts.append(bevelled('wall', (0.0010, h, 0.0168), (side * (w / 2 + 0.0003), 0, -0.0085), DEEP, 0))
        parts.append(bevelled('wall', (w, 0.0010, 0.0168), (0, side * (h / 2 + 0.0003), -0.0085), DEEP, 0))
        parts.append(bevelled('slot', (0.0072, 0.0024, 0.0004) if big else (0.0022, 0.0050, 0.0004),
                              (side * (0.0065 if big else 0.0068), 0.0032 if big else -0.0010, -0.0011), HOLE, 0))
    parts.append(bevelled('slot', (0.0072, 0.0024, 0.0004) if big else (0.0022, 0.0050, 0.0004), (0, -0.0036 if big else 0.0014, -0.0011), HOLE, 0))
    obj = join(parts, f'outlet-iec-{kind}')
    add_material(obj, f'outlet-iec-{kind}', WHITE)
    export_glb(obj, f'outlet-iec-{kind}.glb')


def build_qsfp_pull_loop():
    """Flexible pull tab of a QSFP head, shown only in near LOD."""
    clear_scene()
    parts = [bevelled('qsfp-loop', (0.0014, 0.0011, 0.030), (side * 0.0058, 0.0058, -0.0260), WHITE, 0.0004, 1) for side in (-1, 1)]
    parts += [bevelled('qsfp-loop-grip', (0.0130, 0.0013, 0.0110), (0, 0.0058, -0.0400), WHITE, 0.0005, 1),
              bevelled('qsfp-loop-root', (0.0130, 0.0011, 0.0030), (0, 0.0058, -0.0125), WHITE, 0.0004, 1)]
    obj = join(parts, 'qsfp-pull-loop')
    add_material(obj, 'qsfp-pull-loop-neutral', WHITE)
    export_glb(obj, 'connector-qsfp-pull-loop.glb')


# ─── SFP/SFP+/SFP28 cage shell (§2.c, V — SFF-8432 Rev 5.1 Table, direct) ──
# Cage opening 14.00mm x 8.95mm, module/cage depth (Dim T) 47.50mm. Modelled
# as a thin-walled shell (opening dims = inner cavity) — reference geometry
# for Sesi 3b's device faceplates; not wired into the live scene this
# session (full chassis modelling is out of Sesi 3a's scope).
def build_sfp_cage():
    clear_scene()
    wall = 0.0005
    outer = box('sfp-cage-outer', 0.014 + 2 * wall, 0.00895 + 2 * wall, 0.0475, 0.0)
    inner = box('sfp-cage-inner', 0.014, 0.00895, 0.0475 + 0.002, 0.001)
    mod = outer.modifiers.new('cut', 'BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.object = inner
    bpy.context.view_layer.objects.active = outer
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)
    outer.name = 'sfp-cage'
    add_material(outer, 'cage-metal', (0.55, 0.56, 0.58))
    export_glb(outer, 'cage-sfp.glb')


# ─── QSFP+/QSFP28 cage shell (§2.c, V — SFF-8663 Rev 1.7 Table 5-1) ────────
# Width = Cage Footprint Width #20 (22.15mm min). "Height" here is Width of
# Component Free Area #17 (15.02mm max) — the clearest second verified
# cross-section number in Table 5-1; NOT a literal claim that #20 x #17 is
# the cage's full envelope, just the two verified numbers used as width x
# height for this reference shell. Depth = Datum L/K-to-PCB-edge #3 (37.00mm
# max). Reserved for Sesi 3b; not wired into the live scene this session.
def build_qsfp_cage():
    clear_scene()
    wall = 0.0005
    outer = box('qsfp-cage-outer', 0.02215 + 2 * wall, 0.01502 + 2 * wall, 0.037, 0.0)
    inner = box('qsfp-cage-inner', 0.02215, 0.01502, 0.037 + 0.002, 0.001)
    mod = outer.modifiers.new('cut', 'BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.object = inner
    bpy.context.view_layer.objects.active = outer
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)
    outer.name = 'qsfp-cage'
    add_material(outer, 'cage-metal', (0.55, 0.56, 0.58))
    export_glb(outer, 'cage-qsfp.glb')


# ─── MikroTik CCR2004-1G-12S+2XS chassis (wave 1, V — official vendor) ────
def build_chassis_mikrotik_ccr2004():
    """Official 443 x 224 x 44 mm envelope + representative vent pattern.

    Source: https://mikrotik.com/product/ccr2004_1g_12s_2xs and official
    brochure https://cdn.mikrotik.com/web-assets/product_files/
    CCR2004-1G-12S2XS_230155.pdf. The brochure also verifies the visible
    12x SFP+, 2x SFP28, dual AC and two-fan character; exact offsets are not
    published and remain catalog/visual proportions in rack3d.ts.
    """
    build_mikrotik_chassis(
        'chassis-mikrotik-ccr2004', 'chassis-mikrotik-ccr2004.glb',
        0.443, 0.224, 0.044, top_rows=13, side_rows=7,
    )


# ─── MikroTik CRS317-1G-16S+RM chassis (wave 1, V — official vendor) ───────
# Case dimensions 443(W) x 224(D) x 44(H) mm, independently present on both
# https://mikrotik.com/product/crs317_1g_16s_rm and the official hardware
# manual. Port counts are also verified there (16x SFP+, 1x GbE, 1x RJ45
# console). The official image is used only for ventilation proportions;
# rack3d.ts keeps the catalog-driven faceplate/cages and cable anchors. No
# vendor logo, image, CAD, texture, or mesh is imported.
def build_chassis_mikrotik_crs317():
    build_mikrotik_chassis(
        'chassis-mikrotik-crs317', 'chassis-mikrotik-crs317.glb',
        0.443, 0.224, 0.044, top_rows=16, side_rows=8,
    )


# ─── MikroTik CRS328-24P-4S+RM chassis (wave 1, V — official vendor) ────────
# 443 x 300 x 44 mm: https://mikrotik.com/product/crs328_24p_4s_rm and
# https://manual.mikrotik.com/hardware/crs328-24p-4s-plus-rm/.
# Official imagery verifies three RJ45 blocks, four SFP+ cages and the white
# case. Exact offsets are unpublished; the app's catalog faceplate retains
# the visual proportions and live cable anchors, without duplicate GLB ports.
def build_chassis_mikrotik_crs328():
    build_mikrotik_chassis(
        'chassis-mikrotik-crs328', 'chassis-mikrotik-crs328.glb',
        0.443, 0.300, 0.044, top_rows=18, side_rows=10,
    )


def render_device_preview(filename, camera_y, ortho_scale=0.58):
    """Render a local QA view of the current device scene."""
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.light = 'STUDIO'
    scene.display.shading.studio_light = 'paint.sl'
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = 'WORLD'
    scene.render.resolution_x, scene.render.resolution_y = 1400, 700
    scene.render.resolution_percentage = 100
    scene.world.color = (0.025, 0.025, 0.025)
    bpy.ops.object.camera_add(location=(0.46, camera_y, 0.25))
    camera = bpy.context.object
    camera.name = 'qa-camera'
    camera.rotation_euler = (Vector((0, 0, 0)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera.data.type = 'ORTHO'
    camera.data.ortho_scale = ortho_scale
    scene.camera = camera
    os.makedirs(QA_DIR, exist_ok=True)
    scene.render.filepath = os.path.join(QA_DIR, filename)
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(camera, do_unlink=True)


def build_huawei_ma5800_x2():
    """SmartAX MA5800-X2 from Huawei's labeled series specification.

    Primary source: https://e.huawei.com/en/products/optical-access/ma5800
    verifies a 442(W) x 268.7(D) x 88.1(H)mm body excluding ears, plus
    482.6mm IEC ear width. It verifies five slot identities (power 0,
    service/uplink 1-2, control 3-4), but not fitted cards, port positions or
    LEDs. The front therefore uses five blank generic blades: no logo, text,
    port, LED, photo, CAD or texture is copied or invented.
    """
    clear_scene()
    w, d, h = 0.442, 0.2687, 0.0881
    front_y, rear_y = -d / 2 + 0.0015, d / 2 - 0.001
    steel = (0.34, 0.36, 0.37)
    panel = (0.12, 0.13, 0.14)
    blade = (0.24, 0.26, 0.27)

    # Panels stay inside the verified body envelope; every front cue reaches
    # the front plane instead of being occluded by the shell.
    painted_box('ma5800-x2-shell', (w, d - 0.004, h), (0, 0, 0),
                'ma5800-x2-steel', steel, 0.45)
    painted_box('ma5800-x2-front-panel', (w, 0.001, h), (0, front_y, 0),
                'ma5800-x2-panel', panel, 0.32)
    painted_box('ma5800-x2-rear-panel', (w, 0.002, h), (0, rear_y, 0),
                'ma5800-x2-panel', panel, 0.32)

    ear_w = (0.4826 - w) / 2
    for sign, side in ((-1, 'left'), (1, 'right')):
        painted_box(f'ma5800-x2-{side}-iec-ear', (ear_w, 0.003, h),
                    (sign * (w / 2 + ear_w / 2), -d / 2 + 0.0015, 0),
                    'ma5800-x2-steel', steel, 0.45)

    margin, gap = 0.015, 0.004
    blade_w = (w - 2 * margin - 4 * gap) / 5
    for index in range(5):
        x = -w / 2 + margin + blade_w / 2 + index * (blade_w + gap)
        painted_box(f'ma5800-x2-generic-slot-{index}',
                    (blade_w, 0.001, h - 0.018), (x, -d / 2 + 0.0005, 0),
                    'ma5800-x2-generic-blades', blade, 0.38)

    compact_scene_by_material('ma5800-x2')
    export_visual_glb('brands/huawei/ma5800-x2.glb')
    if '--preview-ma5800-x2' in sys.argv:
        render_device_preview('ma5800-x2-front.png', -0.65)
        render_device_preview('ma5800-x2-rear.png', 0.65)


def build_huawei_s5735_l48t4s_a_v2():
    """Huawei CloudEngine S5735-L48T4S-A-V2, 1U fixed-port access switch.

    Primary sources (Huawei, all V unless noted):
    * CloudEngine S5700 Hardware Description EDOC1100277349, entry
      S5735-L48T4S-A-V2 (98012033), Table 4-419..4-421, Figure 4-136:
      https://support.huawei.com/enterprise/en/doc/EDOC1100277349/268e53f4/s5735-l48t4s-a-v2-98012033
      48 RJ45 in two rows, a 2x2 block of 4 SFP to their right, then the
      console, then MODE/PNP buttons; rear ground screw (left), AC inlet
      (right), built-in AC PSU, airflow left to right.
    * Port numbering conventions (top to bottom, then left to right from 1/0/1):
      https://support.huawei.com/enterprise/en/doc/EDOC1100277349/884016b/port-numbering-conventions
    * Datasheet S5735-L-V2: 43.6(H) x 442(W) x 220(D)mm, body width.

    UNVERIFIED, so generic: exact port pitch and offsets, the PWR/SYS/MST/ID
    LED order (drawn as one generic cluster), the 19-inch ear shape (EIA-310
    482.6mm face width) and the AC inlet size. No fan grille is drawn because
    the doc gives no position. No logo, text, photo, CAD or texture.

    Shell sits BETWEEN the front and rear panels (C9300 lesson), so every
    front and rear cue reaches its outer plane instead of being buried.
    """
    clear_scene()
    w, d, h = 0.442, 0.220, 0.0436
    f0, r0 = -d / 2, d / 2            # outer front / rear planes
    steel = (0.34, 0.36, 0.37)
    panel = (0.12, 0.13, 0.14)
    metal = (0.36, 0.38, 0.40)
    shadow = (0.004, 0.005, 0.006)
    gold = (0.54, 0.37, 0.14)

    painted_box('s5735-shell', (w, d - 0.006, h), (0, 0, 0),
                's5735-steel', steel, 0.45)
    painted_box('s5735-front-panel', (w, 0.002, h), (0, f0 + 0.002, 0),
                's5735-panel', panel, 0.32)    # y in [f0+0.001, f0+0.003]
    painted_box('s5735-rear-panel', (w, 0.002, h), (0, r0 - 0.002, 0),
                's5735-panel', panel, 0.32)    # y in [r0-0.003, r0-0.001]
    ear_w = (0.4826 - w) / 2
    for sign, side in ((-1, 'left'), (1, 'right')):
        painted_box(f's5735-{side}-ear', (ear_w, 0.003, h),
                    (sign * (w / 2 + ear_w / 2), f0 + 0.0015, 0),
                    's5735-steel', steel, 0.45)

    face = f0 + 0.001                  # front panel's outer face
    rows = (0.0082, -0.0082)           # top, bottom
    # 48 RJ45, 24 columns in 4 groups of 6. Huawei numbers top to bottom, then
    # left to right: port n sits in column (n-1)//2, row (n-1)%2 (0 = top).
    for n in range(1, 49):
        col, row = divmod(n - 1, 2)
        x = -0.2075 + col * 0.0130 + (col // 6) * 0.006
        z = rows[row]
        painted_box(f'ge-{n}-bezel', (0.0119, 0.0010, 0.0091), (x, face - 0.0001, z),
                    's5735-nickel', metal, 0.52)
        painted_box(f'ge-{n}-mouth', (0.0100, 0.0008, 0.0072), (x, f0 + 0.0006, z),
                    's5735-shadow', shadow)
        painted_box(f'ge-{n}-contacts', (0.0070, 0.0004, 0.0012), (x, f0 + 0.0002, z - 0.0020),
                    's5735-gold', gold, 0.55)
    # 4 SFP in a 2x2 block, same top-to-bottom then left-to-right order.
    for j in range(4):
        col, row = divmod(j, 2)
        x = 0.1335 + col * 0.0150
        z = rows[row]
        painted_box(f'sfp-{j + 1}-cage', (0.0134, 0.0010, 0.0085), (x, face - 0.0001, z),
                    's5735-nickel', metal, 0.52)
        painted_box(f'sfp-{j + 1}-mouth', (0.0116, 0.0008, 0.0062), (x, f0 + 0.0006, z),
                    's5735-shadow', shadow)
    # Console (RJ45, top row), then the MODE (top) and PNP (below) buttons.
    painted_box('console-bezel', (0.0119, 0.0010, 0.0091), (0.1765, face - 0.0001, rows[0]),
                's5735-nickel', metal, 0.52)
    painted_box('console-mouth', (0.0100, 0.0008, 0.0072), (0.1765, f0 + 0.0006, rows[0]),
                's5735-shadow', shadow)
    for name, z in (('mode', rows[0]), ('pnp', rows[1])):
        painted_cylinder(f'btn-{name}', 0.0024, 0.0012, (0.2015, f0 + 0.0006, z),
                         's5735-button', (0.20, 0.21, 0.22), 0.25)
    # PWR/SYS/MST/ID: order UNVERIFIED, so one generic cluster of four dots.
    for i in range(4):
        painted_box(f'led-generic-{i}', (0.0022, 0.0006, 0.0022),
                    (0.1695 + i * 0.0035, f0 + 0.0003, rows[1]),
                    's5735-led', (0.30, 0.52, 0.40))

    # Rear, seen from behind as Huawei's figure shows it (so model +X is the
    # viewer's left): ground screw left, AC inlet right, strap hole beside it.
    # The PSU is built in, so there are no bays. Rear cues protrude 1mm past
    # the panel face, to the exact outer rear plane.
    painted_cylinder('rear-ground-screw', 0.0035, 0.0030, (0.2075, r0 - 0.0015, 0),
                     's5735-gold', gold, 0.55)
    painted_box('rear-strap-hole', (0.006, 0.0030, 0.004), (-0.150, r0 - 0.0015, 0),
                's5735-shadow', shadow)
    painted_box('rear-ac-inlet', (0.028, 0.0025, 0.020), (-0.1855, r0 - 0.00175, 0),
                's5735-inlet', (0.015, 0.016, 0.018), 0.2)
    painted_box('rear-ac-inlet-pins', (0.016, 0.0006, 0.009), (-0.1855, r0 - 0.0003, 0),
                's5735-shadow', shadow)

    compact_scene_by_material('s5735')
    export_visual_glb('brands/huawei/s5735-l48t4s-a-v2.glb')


def build_mikrotik_hex_rb750gr3():
    """MikroTik hEX RB750Gr3 desktop router from primary vendor evidence.

    MikroTik publishes 113 x 89 x 28 mm without axis labels. Official product
    imagery and the vendor brochure make the W/D/H mapping and cable-facing
    panel a visual observation, not V: a shallow white desktop case with five
    Ethernet ports, the DC jack at their left, top indicators and side USB.
    Inventory is V from:
      https://mikrotik.com/product/RB750Gr3
      https://cdn.mikrotik.com/web-assets/product_files/hEX_250130.pdf
      https://manual.mikrotik.com/hardware/hex/

    Port pitch, offsets, case bevels, LED positions and colours are
    proportional cues. No vendor logo, image, CAD or texture is copied.
    """
    clear_scene()
    w, d, h = 0.113, 0.089, 0.028
    f0 = -d / 2
    case = (0.78, 0.79, 0.76)
    panel = (0.17, 0.18, 0.18)
    nickel = (0.38, 0.40, 0.41)
    shadow = (0.004, 0.005, 0.006)

    # Painted solids never boolean-cut, so no two faces may share a plane
    # (that z-fights into shards, see the S5735 lesson). The shell is trimmed
    # so every cue sits proud of it; the envelope stays w x d x h exactly, set
    # by the outermost front mouths, side mouths and top LEDs.
    painted_box('hex-shell', (w - 0.0016, d - 0.002, h - 0.0004),
                (0, 0.001, -0.0002), 'hex-neutral-case', case, 0.05)
    painted_box('hex-front-panel', (w - 0.010, 0.002, h - 0.007),
                (0, f0 + 0.002, -0.001), 'hex-panel', panel, 0.10)  # y [f0+0.001, f0+0.003]

    def front_socket(name, x, width=0.0125, height=0.0105):
        painted_box(f'{name}-bezel', (width, 0.0010, height),
                    (x, f0 + 0.0009, -0.001), 'hex-nickel', nickel, 0.52)
        painted_box(f'{name}-mouth', (width - 0.0020, 0.0008, height - 0.0020),
                    (x, f0 + 0.0004, -0.001), 'hex-shadow', shadow)

    # Official product/brochure imagery shows the five RJ45 sockets on the
    # cable-facing panel. Exact pitch and offsets are visual, not measured.
    for index, x in enumerate((-0.027, -0.0135, 0, 0.0135, 0.027), 1):
        front_socket(f'ether-{index}', x)
    painted_cylinder('dc-jack-rim', 0.0046, 0.0010,
                     (-0.046, f0 + 0.0009, -0.001), 'hex-nickel', nickel, 0.52)
    painted_cylinder('dc-jack-mouth', 0.0028, 0.0008,
                     (-0.046, f0 + 0.0004, -0.001), 'hex-shadow', shadow)

    # The product page verifies one USB-A port and microSD slot; their side
    # placement and exact offsets are visual observations from official images.
    painted_box('usb2-type-a-bezel', (0.0008, 0.0140, 0.0080),
                (w / 2 - 0.0008, 0.010, -0.001), 'hex-nickel', nickel, 0.52)
    painted_box('usb2-type-a-mouth', (0.0008, 0.0118, 0.0058),
                (w / 2 - 0.0004, 0.010, -0.001), 'hex-shadow', shadow)
    painted_box('microsd-slot', (0.0008, 0.0130, 0.0018),
                (-w / 2 + 0.0004, 0.012, -0.004), 'hex-shadow', shadow)

    # Product imagery exposes PWR/USR plus one indicator per Ethernet port.
    # Names/positions/colors are visual observations, not V specification.
    for index, x in enumerate((-0.040, -0.032, -0.020, -0.010, 0, 0.010, 0.020)):
        painted_box(f'led-{index}', (0.0023, 0.0023, 0.0006),
                    (x, -0.029, h / 2 - 0.0003), 'hex-led', (0.34, 0.56, 0.38))

    compact_scene_by_material('hex')
    export_visual_glb('brands/mikrotik/hex-rb750gr3.glb')
    if '--preview-hex' in sys.argv:
        render_device_preview('hex-front.png', -0.27)
        render_device_preview('hex-rear.png', 0.27)


_SW_STEEL = (0.34, 0.36, 0.37)
_SW_PANEL = (0.12, 0.13, 0.14)
_SW_METAL = (0.36, 0.38, 0.40)
_SW_SHADOW = (0.004, 0.005, 0.006)
_SW_GOLD = (0.54, 0.37, 0.14)
_SW_ROWS = (0.0082, -0.0082)       # top, bottom


_SW_CAVITY = (0.035, 0.037, 0.040)
_MATTE_DARK = (0.055, 0.058, 0.062)   # default chassis when the vendor colour is not verified: matte dark grey
_LED_RGB = {'green': (0.10, 0.85, 0.30), 'amber': (0.95, 0.55, 0.05), 'blue': (0.15, 0.45, 0.95), 'off': (0.10, 0.11, 0.10)}


def led_dot(prefix, edge, side, x, z, colour='green', size=0.0022):
    """Status LED: an emissive lens 0.3 mm proud of the surface at `edge` (side +1 front, -1 rear; static, unhooked)."""
    name = f'{prefix}-led-{colour}'
    obj = painted_box(f'{name}-{x:.4f}-{z:.4f}', (size, 0.0006, size), (x, edge - side * 0.0003, z), name, _LED_RGB[colour])
    mat = obj.data.materials[0]
    if colour != 'off' and mat.node_tree:
        bsdf = mat.node_tree.nodes.get('Principled BSDF')
        bsdf.inputs['Emission Color'].default_value = (*_LED_RGB[colour], 1)
        bsdf.inputs['Emission Strength'].default_value = 1.2
    return obj


def cavity(prefix, name, edge, side, x, z, width, height, kind='rj45', face_y=None, out_y=None):
    """A real port opening on the panel of builder plane `edge` (side +1 front, -1 rear): four walls from the panel face
    (`face_y`, default edge + side*1mm, the legacy panel face) out to the envelope plane (`out_y`, default
    edge - side*_FACE_RECESS), a near-black floor on the face and, per kind, gold contacts plus a latch notch
    (RJ45/console), a lighter card-edge slot (SFP/QSFP) or ferrule sleeves (LC). Walls stay narrower than any pitch."""
    face_y = edge + side * 0.001 if face_y is None else face_y
    out_y = edge - side * _FACE_RECESS if out_y is None else out_y
    d, y = abs(face_y - out_y), (face_y + out_y) / 2
    t = 0.0006 if kind in ('sfp', 'qsfp') else 0.0008
    wall = (f'{prefix}-nickel', _SW_METAL, 0.52) if kind in ('sfp', 'qsfp', 'usb') else (f'{prefix}-cavity', _SW_CAVITY, 0.0)
    for dx, dz, sw, sh in ((0, height / 2 - t / 2, width, t), (0, -height / 2 + t / 2, width, t),
                           (-width / 2 + t / 2, 0, t, height - 2 * t), (width / 2 - t / 2, 0, t, height - 2 * t)):
        painted_box(f'{name}-wall', (sw, d, sh), (x + dx, y, z + dz), wall[0], wall[1], wall[2])
    floor_y = face_y - side * 0.0004  # just proud of the panel face (and of a blank blade lying on it)
    out = -side * 0.0003
    painted_box(f'{name}-floor', (width - 2 * t, 0.0004, height - 2 * t), (x, floor_y, z), f'{prefix}-shadow', _SW_SHADOW)
    if kind in ('rj45', 'console'):
        painted_box(f'{name}-contacts', (width * 0.58, 0.0004, 0.0012),
                    (x, floor_y + out, z + height / 2 - t - 0.0012), f'{prefix}-gold', _SW_GOLD, 0.55)
        painted_box(f'{name}-notch', (width * 0.30, d, 0.0016), (x, y, z - height / 2 - 0.0008), f'{prefix}-shadow', _SW_SHADOW)
    elif kind in ('sfp', 'qsfp'):
        painted_box(f'{name}-card', (width * 0.62, 0.0004, 0.0010), (x, floor_y + out, z), f'{prefix}-cavity', _SW_CAVITY)
    elif kind == 'lc':  # duplex adapter: two ferrule sleeves stacked in the opening
        for dz in (-height * 0.22, height * 0.22):
            painted_box(f'{name}-sleeve', (width * 0.34, 0.0004, width * 0.34), (x, floor_y + out, z + dz),
                        f'{prefix}-sleeve', (0.62, 0.64, 0.60), 0.1)


def vent_slots(prefix, edge, side, x, z, width, height, n, axis='x'):
    """`n` dark ventilation slots just proud of the surface at `edge` (side +1 front, -1 rear; axis 'x' = horizontal slots)."""
    for k in range(n):
        if axis == 'x':
            pos, size = (x, edge - side * 0.0002, z + height / 2 - (k + .5) * height / n), (width, 0.0004, height / n * .45)
        else:
            pos, size = (x - width / 2 + (k + .5) * width / n, edge - side * 0.0002, z), (width / n * .45, 0.0004, height)
        painted_box(f'{prefix}-vent-{edge:.3f}-{x:.3f}-{z:.3f}-{k}', size, pos, f'{prefix}-vent', _SW_SHADOW)


def side_vents(prefix, w, d, h, x_front, n=8, length=0.06):
    """Side-wall intake slots on both flanks near the front (authored cue): slots run along the depth."""
    for sign in (-1, 1):
        for k in range(n):
            y = x_front + 0.020 + k * (length / n)
            painted_box(f'{prefix}-side-vent-{sign}-{k}', (0.0002, length / n * .45, h * .42),
                        (sign * (w / 2 + 0.0001), y, 0), f'{prefix}-vent', _SW_SHADOW)


def _detail_panels(prefix, w, d, h, panel, panel_metal, ears=True, ear_rgb=None, vents=True, shell=None):
    """Shell + recessed front/rear panels with a rolled lip, a top-cover seam, side vents and slotted EIA ears.

    The panels sit 3.5 mm inside the published envelope, so port cavities get real depth and the face reads as a
    pressed bezel; the outer envelope (W x D x H, ears 482.6 mm) is unchanged. Returns builder planes 2.5 mm inside the
    envelope: every legacy offset (f0 + 0.3 mm ...) then still lands on the panel face exactly as before."""
    global _FACE_RECESS
    clear_scene()
    r = 0.0035                     # panel face depth behind the envelope plane
    _FACE_RECESS = r - 0.001       # builder plane = legacy panel position, so old part offsets land on the new face
    f0, r0 = -d / 2, d / 2
    # Chassis colour per vendor (RC4 r2 renders: the old bare brushed silver read wrong); unverified = matte dark grey.
    steel = shell or _MATTE_DARK
    painted_box(f'{prefix}-shell', (w, d - 2 * (r + 0.002), h), (0, 0, 0), f'{prefix}-steel', steel, 0.05)
    for edge, side, tag in ((f0, 1, 'front'), (r0, -1, 'rear')):
        painted_box(f'{prefix}-{tag}', (w - 0.002, 0.002, h - 0.002), (0, edge + side * (r + 0.001), 0),
                    f'{prefix}-panel', panel, panel_metal)
        lip = 0.0011
        for dz in (h / 2 - lip / 2, -h / 2 + lip / 2):
            painted_box(f'{prefix}-{tag}-lip-h', (w, r + 0.002, lip), (0, edge + side * (r + 0.002) / 2, dz),
                        f'{prefix}-steel', steel, 0.05)
        for dx in (w / 2 - lip / 2, -w / 2 + lip / 2):
            painted_box(f'{prefix}-{tag}-lip-v', (lip, r + 0.002, h - 2 * lip), (dx, edge + side * (r + 0.002) / 2, 0),
                        f'{prefix}-steel', steel, 0.05)
    painted_box(f'{prefix}-cover-seam', (w - 0.004, 0.0008, 0.0002), (0, f0 + 0.045, h / 2 + 0.0001), f'{prefix}-shadow', _SW_SHADOW)
    if vents:
        side_vents(prefix, w, d, h, f0)
    ear_w = (0.4826 - w) / 2
    if ears and ear_w > 0.002:
        er = ear_rgb or steel
        for sign, tag in ((-1, 'left'), (1, 'right')):
            ex = sign * (w / 2 + ear_w / 2)
            painted_box(f'{prefix}-{tag}-ear', (ear_w, 0.003, h), (ex, f0 + 0.0019, 0), f'{prefix}-ear', er, 0.05)
            for dz in ((-h / 2 + 0.0063, h / 2 - 0.0063) if h < 0.06 else (-h / 2 + 0.0063, 0, h / 2 - 0.0063)):
                painted_box(f'{prefix}-{tag}-ear-slot', (min(0.0095, ear_w * .55), 0.0004, 0.0066),
                            (ex, f0 + 0.0002, dz), f'{prefix}-shadow', _SW_SHADOW)
    return f0 + _FACE_RECESS, r0 - _FACE_RECESS


def switch_body(prefix, w, d, h):
    """Rack switch body shared by the generic-panel builders below (recessed panels, see _detail_panels).
    Returns the outer front/rear planes (f0, r0). Ears are generic EIA-310 482.6mm plates (UNVERIFIED)."""
    return _detail_panels(prefix, w, d, h, _SW_PANEL, 0.05)


def port_hook(name, x, y, z, ordinal, ifname, pack_type):
    """`port_NNN` empty at a connector centre (FIDELITY.md hook convention; blender -Y front)."""
    obj = bpy.data.objects.new(name, None)
    obj.location = (x, y, z)
    obj['ordinal'], obj['ifname'], obj['pack_type'] = ordinal, ifname, pack_type
    bpy.context.scene.collection.objects.link(obj)
    return obj


def key_hook(action, x, y, z, size=0.007):
    """`btn_<action>` empty on a drawn button (FIDELITY.md hook convention)."""
    obj = bpy.data.objects.new(f'btn_{action}', None)
    obj.location = (x, y, z)
    obj['action'], obj['w_mm'], obj['h_mm'] = action, size * 1000, size * 1000
    bpy.context.scene.collection.objects.link(obj)


def switch_socket(prefix, name, edge, side, x, z, width, height, contacts=False, kind=None, hook=None):
    """Port cavity on the front (side=+1, edge=f0) or rear (side=-1, edge=r0) panel; `contacts` marks an RJ45/console
    jack, otherwise a cage. `hook` = (ordinal, ifname, pack_type) adds the port_NNN empty."""
    cavity(prefix, name, edge, side, x, z, width, height, kind or ('rj45' if contacts else 'sfp'))
    if hook:
        port_hook(f'port_{hook[0]:03d}', x, edge, z, *hook)


def switch_grid(prefix, name, f0, count, x0, pitch, width, height,
                gap_every=0, gap=0.0, contacts=False, hooks=None):
    """Two-row field numbered top to bottom, then left to right (column-major),
    with an optional extra gap after every `gap_every` columns. `hooks` = (first ordinal, [ifname...], pack_type)."""
    for i in range(count):
        col, row = divmod(i, 2)
        x = x0 + col * pitch + (col // gap_every * gap if gap_every else 0)
        hook = (hooks[0] + i, hooks[1][i], hooks[2]) if hooks else None
        switch_socket(prefix, f'{name}-{i + 1}', f0, 1, x, _SW_ROWS[row], width, height, contacts, hook=hook)


def switch_led(prefix, f0, x, z, colour='green'):
    """Front LED on the panel face (`f0` = builder plane, face at f0 + 1 mm)."""
    led_dot(prefix, f0 + 0.001, 1, x, z, colour)


def switch_inlet(prefix, r0, x):
    painted_box('rear-ac-inlet', (0.028, 0.0025, 0.020), (x, r0 - 0.00175, 0),
                f'{prefix}-inlet', (0.015, 0.016, 0.018), 0.2)
    painted_box('rear-ac-inlet-pins', (0.016, 0.0006, 0.009), (x, r0 - 0.0003, 0),
                f'{prefix}-shadow', _SW_SHADOW)


def build_tplink_sg3428x():
    """TP-Link Omada SG3428X, 1U fanless L2+ managed switch.

    V (TP-Link SG3428X V1.30 datasheet, 6 pages, W x D x H labelled):
    440 x 180 x 44 mm body; 24 RJ45 10/100/1000, 4 SFP+ 1/10G, one RJ45 console
    and one Micro-USB console; fanless; AC input:
      https://static.tp-link.com/upload/product-overview/2025/202505/20250514/Omada%2010-Gigabit%20L2+%20Managed%20Switch%20SG3428X%20datasheet.pdf

    UNVERIFIED, so generic: which panel each port sits on, port pitch and
    offsets, SFP+ block shape, numbering walk, console side, LED names and
    order, AC inlet position and the ear shape. No logo, photo, CAD or texture.
    """
    f0, r0 = switch_body('sg3428x', 0.440, 0.180, 0.044)
    switch_grid('sg3428x', 'ge', f0, 24, -0.195, 0.014, 0.0119, 0.0091,
                gap_every=6, gap=0.006, contacts=True)
    switch_grid('sg3428x', 'sfpplus', f0, 4, 0.150, 0.0155, 0.0134, 0.0085)
    switch_socket('sg3428x', 'console-rj45', f0, 1, 0.040, _SW_ROWS[0], 0.0119, 0.0091, True)
    switch_socket('sg3428x', 'console-micro-usb', f0, 1, 0.040, _SW_ROWS[1], 0.0080, 0.0035)
    switch_led('sg3428x', f0, 0.0775, _SW_ROWS[0])
    switch_inlet('sg3428x', r0, -0.180)     # fanless (V): no grille drawn
    compact_scene_by_material('sg3428x')
    export_visual_glb('brands/tp-link/omada-sg3428x.glb')


def build_alliedtelesis_x230_28gp():
    """Allied Telesis x230-28GP, 1U L3 edge PoE+ switch.

    V (Allied Telesis x230 Series datasheet, physical table with Width, Depth,
    Height columns): 440 x 290 x 44 mm; 24 RJ45 10/100/1000T PoE+, 4 SFP,
    a front console port and an SD/SDHC slot; internal AC PSU; fans present:
      https://www.alliedtelesis.com/wp-content/uploads/2026/05/ati-x230series-ds.pdf

    UNVERIFIED, so generic: port positions and numbering walk, SFP block
    shape, console connector type, SD slot position, LED names, fan count and
    position (no grille drawn), AC inlet position and ear shape (the datasheet
    lists no rack kit for the x230-28). No logo, photo, CAD or texture.
    """
    f0, r0 = switch_body('x230', 0.440, 0.290, 0.044)
    switch_grid('x230', 'ge', f0, 24, -0.195, 0.014, 0.0119, 0.0091,
                gap_every=6, gap=0.006, contacts=True)
    switch_grid('x230', 'sfp', f0, 4, 0.150, 0.0155, 0.0134, 0.0085)
    switch_socket('x230', 'console', f0, 1, 0.040, _SW_ROWS[0], 0.0119, 0.0091, True)
    switch_socket('x230', 'sd-slot', f0, 1, 0.040, _SW_ROWS[1], 0.0140, 0.0030)
    switch_led('x230', f0, 0.0775, _SW_ROWS[0])
    switch_inlet('x230', r0, -0.180)
    compact_scene_by_material('x230')
    export_visual_glb('brands/allied-telesis/x230-28gp.glb')


def build_fs_s5860_48sc():
    """FS.com S5860-48SC, 1U L3 aggregation switch.

    V (FS S5860 Series datasheet, physical table with Dimensions H x W x D):
    44 x 442 x 387 mm; 48 SFP+ 1/10G, 8 QSFP28, one mgmt RJ45, one RJ45
    console and one USB port; two hot-swap PSUs and four hot-swap fan modules:
      https://img-en.fs.com/file/datasheet/s5860-series-switches-datasheet.pdf

    UNVERIFIED, so generic: which panel each port sits on (the USB is drawn on
    the rear), port pitch and offsets, QSFP28 block shape, numbering walk, LED
    names, PSU/fan module positions and sizes, and the ear shape. No logo,
    photo, CAD or texture.
    """
    f0, r0 = switch_body('fs5860', 0.442, 0.387, 0.044)
    switch_grid('fs5860', 'sfpplus', f0, 48, -0.2125, 0.0132, 0.0122, 0.0085,
                gap_every=8, gap=0.003)
    switch_grid('fs5860', 'qsfp28', f0, 8, 0.1285, 0.0178, 0.0165, 0.0085)
    switch_socket('fs5860', 'mgmt', f0, 1, 0.2035, _SW_ROWS[0], 0.0119, 0.0091, True)
    switch_socket('fs5860', 'console', f0, 1, 0.2035, _SW_ROWS[1], 0.0119, 0.0091, True)
    switch_socket('fs5860', 'usb', r0, -1, 0.190, 0.0, 0.0145, 0.0065)
    for i, x in enumerate((-0.170, -0.090)):                   # 2 PSUs (V)
        painted_box(f'psu-{i + 1}', (0.070, 0.0025, 0.040), (x, r0 - 0.00175, 0),
                    'fs5860-inlet', (0.015, 0.016, 0.018), 0.2)
        painted_box(f'psu-{i + 1}-pins', (0.016, 0.0006, 0.009), (x + 0.020, r0 - 0.0003, 0),
                    'fs5860-shadow', _SW_SHADOW)
    for i, x in enumerate((0.0, 0.050, 0.100, 0.150)):         # 4 fans (V)
        painted_box(f'fan-{i + 1}', (0.040, 0.0025, 0.040), (x, r0 - 0.00175, 0),
                    'fs5860-inlet', (0.015, 0.016, 0.018), 0.2)
        painted_box(f'fan-{i + 1}-grille', (0.032, 0.0006, 0.032), (x, r0 - 0.0003, 0),
                    'fs5860-shadow', _SW_SHADOW)
    compact_scene_by_material('fs5860')
    export_visual_glb('brands/fs-com/s5860-48sc.glb')


def build_forcepoint_n60l():
    """Forcepoint N60L desktop NGFW, authored from the Rev D hardware guide.

    V: 225 x 150 x 44 mm; front SIM, USB and indicator groups; rear 2x2
    Ethernet, console/USB, DC, power, ground and two LTE antenna connectors:
      https://help.forcepoint.com/docs/ngfw/hw/ngfw_hg_desktop_60_rev_0_d_en-us.pdf
    LED colours are V(2nd) from the N60 Rev B guide, except LTE colour which
    remains UNVERIFIED. Exact offsets and vent pitch are proportional cues.
    No vendor artwork, text, CAD, photo or texture is used.
    """
    w, d, h = 0.225, 0.150, 0.044
    panel = (0.03, 0.031, 0.034)  # dark faceplate (RC4 r4: 0.08 read mid grey)
    nickel = (0.37, 0.39, 0.40)
    shadow = (0.004, 0.005, 0.006)
    green, amber = (0.20, 0.68, 0.30), (0.88, 0.48, 0.08)
    # RC4 round 3: recessed panels with lip and cover seam (desktop: no ears); its own V side vents stay below.
    f0, r0 = _detail_panels('n60l', w, d, h, panel, 0.05, ears=False, vents=False)  # colour unverified: matte dark grey
    # V side ventilation presence; pitch/count are proportional.
    for side in (-1, 1):
        for index in range(7):
            painted_box(f'n60l-side-vent-{side}-{index}', (0.0004, 0.010, 0.0025),
                        (side * (w / 2 + 0.0002), -0.030 + index * 0.010, 0),
                        'n60l-vent', shadow)

    # Front: Nano-SIM, USB, Ethernet indicator matrix, STATUS/MGMT/HA, LTE/PWR/SSD.
    painted_box('n60l-sim-slot', (0.020, 0.0008, 0.0023),
                (-0.090, f0 + 0.0004, 0), 'n60l-shadow', shadow)
    switch_socket('n60l', 'n60l-front-usb', f0, 1, -0.061, 0, 0.014, 0.008, kind='usb')
    for col, x in enumerate((-0.025, -0.010)):
        for row, z in enumerate((0.013, 0.0045, -0.0045, -0.013)):
            painted_box(f'n60l-eth-led-{col}-{row}', (0.0025, 0.0006, 0.0025),
                        (x, f0 + 0.0003, z), 'n60l-led-green', green)
    for index, z in enumerate((0.010, 0, -0.010)):
        painted_box(f'n60l-status-led-{index}', (0.0027, 0.0006, 0.0027),
                    (0.030, f0 + 0.0003, z), 'n60l-led-green', green)
    for index, z in enumerate((0.013, 0, -0.013)):
        painted_box(f'n60l-right-led-{index}', (0.0027, 0.0006, 0.0027),
                    (0.072, f0 + 0.0003, z),
                    'n60l-led-amber' if index == 0 else 'n60l-led-green', amber if index == 0 else green)

    def rear_socket(name, x, z, width=0.012, height=0.009, kind='rj45', hook=None):
        switch_socket('n60l', name, r0, -1, x, z, width, height, kind=kind, hook=hook)

    painted_cylinder('n60l-ground', 0.003, 0.002, (-0.098, r0 - 0.001, -0.011),
                     'n60l-nickel', nickel, 0.52)
    painted_cylinder('n60l-dc-in', 0.0042, 0.0012, (-0.078, r0 - 0.0006, -0.006),
                     'n60l-shadow', shadow)
    for col, x in enumerate((-0.047, -0.031)):
        for row, z in enumerate((0.007, -0.007)):
            n = col * 2 + row + 1  # pack eth1..eth4, walked column by column (order UNVERIFIED)
            rear_socket(f'n60l-ether-{col}-{row}', x, z, hook=(n, f'eth{n}', 'eth'))
    rear_socket('n60l-console', 0.006, 0.007)
    rear_socket('n60l-rear-usb', 0.006, -0.007, 0.014, 0.008, 'usb')
    painted_cylinder('n60l-power-button', 0.004, 0.0012, (0.083, r0 - 0.0006, -0.006),
                     'n60l-button', (0.20, 0.21, 0.22), 0.25)
    key_hook('power', 0.083, r0, -0.006, 0.008)
    for index, x in enumerate((-0.098, 0.098)):
        painted_cylinder(f'n60l-lte-{index}', 0.004, 0.004, (x, r0 - 0.002, 0.014),
                         'n60l-nickel', nickel, 0.52)
        painted_cylinder(f'n60l-lte-{index}-pin', 0.0012, 0.0005, (x, r0 + 0.00025, 0.014), 'n60l-shadow', shadow)

    compact_scene_by_material('n60l')
    export_visual_glb('brands/forcepoint/n60l.glb')
    if '--preview-forcepoint-n60l' in sys.argv:
        render_device_preview('forcepoint-n60l-front-ports.png', -0.34, 0.29)
        render_device_preview('forcepoint-n60l-rear-ports.png', 0.34, 0.29)


def _refresh_rear_psus(prefix, r0, count, x0, pitch, height=0.036):
    """Rear hot-swap power-module cues: module plate, pull handle, C14 inlet cavity, status LED and exhaust slots.
    Dimensions/offsets are not vendor claims."""
    face = r0 - 0.001
    for index in range(count):
        x = x0 + index * pitch
        painted_box(f'{prefix}-psu-{index + 1}', (0.060, 0.0012, height), (x, face + 0.0006, 0),
                    f'{prefix}-inlet', (0.015, 0.016, 0.018), 0.2)
        mod = face + 0.0012
        cavity(prefix, f'{prefix}-psu-{index + 1}-c14', r0, -1, x - 0.012, 0, 0.0240, min(0.0160, height - 0.006), 'c14',
               face_y=mod)  # walls from the module face out to the envelope plane
        painted_box(f'{prefix}-psu-{index + 1}-handle', (0.006, 0.0018, height * 0.72), (x + 0.024, r0 - 0.0009, 0),
                    f'{prefix}-handle', (0.10, 0.11, 0.12), 0.25)
        led_dot(prefix, mod, -1, x + 0.014, height / 2 - 0.004, 'green', 0.0016)
        vent_slots(prefix, mod, -1, x + 0.010, -0.002, 0.008, height * 0.6, 5)


def build_paloalto_pa3410():
    """PA-3410 current-series 1RU NGFW from Palo Alto's hardware reference.

    V: 434.9 x 361.4 x 43.2 mm W x D x H; 12 multigig RJ-45,
    10 SFP/SFP+ and 4 SFP28 data ports; two load-sharing supplies.
    Panel grouping follows the official front-panel diagram. Exact offsets,
    ear geometry and colours are proportional/UNVERIFIED. No vendor artwork.
    """
    f0, r0 = switch_body('pa3410', 0.4349, 0.3614, 0.0432)
    switch_grid('pa3410', 'rj45', f0, 12, -0.190, 0.0142, 0.0119, 0.0091, contacts=True)
    switch_grid('pa3410', 'sfpplus', f0, 10, -0.090, 0.0152, 0.0134, 0.0085)
    switch_grid('pa3410', 'sfp28', f0, 4, 0.018, 0.0152, 0.0134, 0.0085)
    switch_socket('pa3410', 'mgt', f0, 1, 0.083, _SW_ROWS[0], 0.0119, 0.0091, True)
    switch_socket('pa3410', 'console', f0, 1, 0.083, _SW_ROWS[1], 0.0090, 0.0040)
    for index, z in enumerate((0.010, 0, -0.010)):
        switch_led('pa3410', f0, 0.125 + index * 0.008, z)
    _refresh_rear_psus('pa3410', r0, 2, -0.105, 0.075)
    compact_scene_by_material('pa3410')
    export_visual_glb('brands/paloalto/pa-3410.glb')
    if '--preview-sku-refresh' in sys.argv:
        render_device_preview('sku-refresh-pa-3410.png', -0.66, 0.53)


def build_paloalto_pa5550():
    """PA-5550 current-series 3RU NGFW from Palo Alto's hardware reference.

    V: 439.4 x 756.9 x 132.1 mm W x D x H; 16 SFP28, 16 QSFP28 and
    4 QSFP-DD data ports; four load-sharing power bays. The official component
    view verifies the front groups. Exact offsets/colours are UNVERIFIED.
    """
    f0, r0 = switch_body('pa5550', 0.4394, 0.7569, 0.1321)
    for i in range(16):
        row, col = divmod(i, 8)
        switch_socket('pa5550', f'sfp28-{i + 1}', f0, 1,
                      -0.192 + col * 0.020, 0.042 - row * 0.018, 0.0155, 0.010)
    for i in range(16):
        row, col = divmod(i, 8)
        switch_socket('pa5550', f'qsfp28-{i + 1}', f0, 1,
                      -0.192 + col * 0.020, 0.002 - row * 0.020, 0.0175, 0.012)
    for i, x in enumerate((-0.005, 0.020, 0.045, 0.070)):
        switch_socket('pa5550', f'qsfpdd-{i + 1}', f0, 1, x, -0.043, 0.020, 0.014)
    switch_socket('pa5550', 'mgt-a', f0, 1, 0.125, 0.024, 0.0134, 0.0085)
    switch_socket('pa5550', 'mgt-b', f0, 1, 0.125, 0.006, 0.0134, 0.0085)
    for index, z in enumerate((0.040, 0.025, 0.010, -0.005)):
        switch_led('pa5550', f0, 0.180, z)
    _refresh_rear_psus('pa5550', r0, 4, -0.120, 0.078, 0.090)
    compact_scene_by_material('pa5550')
    export_visual_glb('brands/paloalto/pa-5550.glb')
    if '--preview-sku-refresh' in sys.argv:
        render_device_preview('sku-refresh-pa-5550.png', -1.08, 0.76)


def build_fortinet_fg120g():
    """FortiGate 120G from Fortinet's primary series datasheet.

    V: 432 x 254 x 44 mm W x D x H; 16 GE RJ-45 data, 8 GE SFP and
    4 10GE SFP+ ports; dual internal AC supplies. The datasheet panel diagram
    verifies the group order. Exact offsets/colours are UNVERIFIED.
    """
    f0, r0 = switch_body('fg120g', 0.432, 0.254, 0.044)
    switch_grid('fg120g', 'ge', f0, 16, -0.190, 0.0142, 0.0119, 0.0091, contacts=True)
    switch_grid('fg120g', 'sfp', f0, 8, -0.055, 0.0152, 0.0134, 0.0085)
    switch_grid('fg120g', 'sfpplus', f0, 4, 0.020, 0.0152, 0.0134, 0.0085)
    switch_socket('fg120g', 'mgmt', f0, 1, 0.090, _SW_ROWS[0], 0.0119, 0.0091, True)
    switch_socket('fg120g', 'ha', f0, 1, 0.090, _SW_ROWS[1], 0.0119, 0.0091, True)
    for index, z in enumerate((0.010, 0, -0.010)):
        switch_led('fg120g', f0, 0.135, z)
    _refresh_rear_psus('fg120g', r0, 2, -0.070, 0.078)
    compact_scene_by_material('fg120g')
    export_visual_glb('brands/fortinet/fg-120g.glb')
    if '--preview-sku-refresh' in sys.argv:
        render_device_preview('sku-refresh-fg-120g.png', -0.55, 0.52)


def build_draytek_vigor3912():
    """DrayTek Vigor3912 current enterprise gateway from its vendor page.

    V: 443 x 285 x 45 mm W x D x H; 2 SFP+, 2 2.5GbE, 4 switchable GbE
    and 4 fixed GbE ports; one AC input. Official imagery verifies front-panel
    grouping; exact offsets and the 1RU label are UNVERIFIED. No vendor art.
    """
    f0, r0 = _detail_panels('vigor3912', 0.443, 0.285, 0.045, (0.025, 0.026, 0.028), 0.05,
                            shell=(0.045, 0.047, 0.05))  # black front on a dark grey body (RC4 r2 feedback)
    for i, x in enumerate((-0.205, -0.190)):
        switch_socket('vigor3912', f'usb-{i + 1}', f0, 1, x, 0, 0.012, 0.006)
    painted_box('vigor3912-reset', (0.0025, 0.0006, 0.0025),
                (-0.179, f0 + 0.0003, 0), 'vigor3912-shadow', _SW_SHADOW)
    switch_socket('vigor3912', 'console', f0, 1, -0.168, 0, 0.0119, 0.0091, True)
    for i, x in enumerate((-0.142, -0.123)):
        switch_socket('vigor3912', f'sfpplus-{i + 1}', f0, 1, x, 0, 0.0155, 0.009)
    for i, x in enumerate((-0.094, -0.077)):
        switch_socket('vigor3912', f'2p5ge-{i + 1}', f0, 1, x, 0, 0.0125, 0.0095, True)
    for i in range(8):
        switch_socket('vigor3912', f'ge-{i + 1}', f0, 1,
                      -0.045 + i * 0.017, 0, 0.0125, 0.0095, True)
    for x, colour in ((0.115, 'green'), (0.125, 'green'), (0.135, 'off')):  # ACT / USB / DMZ cue (UNVERIFIED)
        switch_led('vigor3912', f0, x, -0.010, colour)
    for i in range(8):  # per-port link LEDs above the GbE row
        switch_led('vigor3912', f0, -0.045 + i * 0.017, 0.0115, 'green' if i < 2 else 'off')
    vent_slots('vigor3912', f0 + 0.001, 1, 0.170, 0, 0.060, 0.030, 7, axis='z')
    vent_slots('vigor3912', r0 - 0.001, -1, 0.040, 0, 0.200, 0.028, 6)
    switch_inlet('vigor3912', r0, -0.165)
    compact_scene_by_material('vigor3912')
    export_visual_glb('brands/draytek/vigor3912.glb')
    if '--preview-sku-refresh' in sys.argv:
        render_device_preview('sku-refresh-vigor3912.png', -0.58, 0.53)


def build_sku_refresh_assets():
    build_paloalto_pa3410()
    build_paloalto_pa5550()
    build_fortinet_fg120g()
    build_draytek_vigor3912()


def _refresh3_rack_chassis(prefix, filename, dimensions, groups, psus=1, preview_scale=0.62):
    """Minimal primary-spec chassis for refresh batch 3.

    `groups` is (name, count, width, height, pitch, contacts). Port pitch,
    offsets, colours and generic rack ears remain UNVERIFIED visual cues.
    The verified envelope and inventory stay exact; no vendor art is used.
    """
    w, d, h = dimensions
    f0, r0 = switch_body(prefix, w, d, h)
    total = sum(((count + 1) // 2) * pitch + 0.008 for _, count, _, _, pitch, _ in groups)
    cursor = -min(w * 0.46, total / 2)
    for name, count, width, height, pitch, contacts in groups:
        switch_grid(prefix, name, f0, count, cursor, pitch, width, height, contacts=contacts)
        cursor += ((count + 1) // 2) * pitch + 0.008
    for index, z in enumerate((0.010, 0, -0.010)):
        switch_led(prefix, f0, min(w * 0.44, cursor + 0.010), z)
    if psus == 1:
        switch_inlet(prefix, r0, -w * 0.36)
    else:
        _refresh_rear_psus(prefix, r0, psus, -w * 0.30, min(0.080, w * 0.18))
    compact_scene_by_material(prefix)
    export_visual_glb(filename)
    if '--preview-sku-refresh3' in sys.argv:
        render_device_preview(f'sku-refresh3-{prefix}.png', -max(0.60, d + 0.22), preview_scale)


def build_sku_refresh3_assets():
    """Nine current successors from primary vendor specifications.

    Cisco's 2026 EoL notice supersedes the assignment lead C8200-1N-4T and
    names C8235-E-G2 as its migration product, so the latest secure-router
    successor is modelled here. Exact source URLs live in the pack manifests
    and the batch-3 research note.
    """
    _refresh3_rack_chassis('c8235-e-g2', 'brands/cisco/c8235-e-g2.glb',
                           (0.4382, 0.3000, 0.0439),
                           [('mgig', 2, 0.0119, 0.0091, 0.0142, True),
                            ('sfpplus', 2, 0.0134, 0.0085, 0.0152, False)], psus=1)
    _refresh3_rack_chassis('arista-48yc8c', 'brands/arista/7050sx3-48yc8c.glb',
                           (0.440, 0.468, 0.044),
                           [('sfp28', 48, 0.0122, 0.0085, 0.0132, False),
                            ('qsfp100', 8, 0.0165, 0.0085, 0.0178, False)], psus=2)
    _refresh3_rack_chassis('arista-32c', 'brands/arista/7050cx3-32c.glb',
                           (0.440, 0.4064, 0.044),
                           [('qsfp100', 32, 0.0165, 0.0090, 0.0178, False),
                            ('sfpplus', 2, 0.0134, 0.0085, 0.0152, False)], psus=2)
    _refresh3_rack_chassis('watchguard-m395', 'brands/watchguard/firebox-m395.glb',
                           (0.310, 0.440, 0.044),
                           [('2p5ge', 12, 0.0119, 0.0091, 0.0142, True),
                            ('sfp', 2, 0.0134, 0.0085, 0.0152, False),
                            ('sfpplus', 2, 0.0134, 0.0085, 0.0152, False)], psus=2)
    _refresh3_rack_chassis('sonicwall-nsa2800', 'brands/sonicwall/nsa-2800.glb',
                           (0.430, 0.325, 0.045),
                           [('ge', 16, 0.0119, 0.0091, 0.0142, True),
                            ('sfpplus', 3, 0.0134, 0.0085, 0.0152, False)], psus=2)
    _refresh3_rack_chassis('stormshield-sn2200', 'brands/stormshield/sn2200.glb',
                           (0.443, 0.610, 0.04445),
                           [('mgmt', 2, 0.0119, 0.0091, 0.0142, True),
                            ('module', 8, 0.0134, 0.0085, 0.0152, False)], psus=2, preview_scale=0.70)
    _refresh3_rack_chassis('netberg-aurora615', 'brands/netberg/aurora-615.glb',
                           (0.440, 0.470, 0.044),
                           [('sfp28', 48, 0.0122, 0.0085, 0.0132, False),
                            ('qsfp28', 8, 0.0165, 0.0085, 0.0178, False)], psus=2)
    _refresh3_rack_chassis('ruckus-icx8200-48p', 'brands/ruckus/icx8200-48p.glb',
                           (0.440, 0.370, 0.044),
                           [('ge-poe', 48, 0.0119, 0.0091, 0.0142, True),
                            ('sfp28', 4, 0.0134, 0.0085, 0.0152, False)], psus=1)

    clear_scene()
    w, d, h = 0.170, 0.162, 0.040
    f0, r0 = -d / 2, d / 2
    painted_box('ltap-lte7-shell', (w, d - 0.006, h), (0, 0, 0),
                'ltap-lte7-case', (0.28, 0.29, 0.27), 0.60)
    painted_box('ltap-lte7-front', (w - 0.010, 0.004, h - 0.006),
                (0, f0 + 0.002, 0), 'ltap-lte7-panel', (0.10, 0.11, 0.10), 0.35)
    switch_socket('ltap-lte7', 'ether1', f0, 1, -0.050, 0, 0.0119, 0.0091, True)
    painted_cylinder('ltap-lte7-dc', 0.004, 0.0012, (-0.020, f0 + 0.0006, 0),
                     'ltap-lte7-shadow', _SW_SHADOW)
    for index, x in enumerate((0.015, 0.026, 0.037, 0.048)):
        switch_led('ltap-lte7', f0, x, 0)
    painted_box('ltap-lte7-rear', (w - 0.010, 0.004, h - 0.006),
                (0, r0 - 0.002, 0), 'ltap-lte7-panel', (0.10, 0.11, 0.10), 0.35)
    compact_scene_by_material('ltap-lte7')
    export_visual_glb('brands/mikrotik/ltap-lte7-kit.glb')
    if '--preview-sku-refresh3' in sys.argv:
        render_device_preview('sku-refresh3-mikrotik-ltap-lte7.png', -0.42, 0.30)


def _refresh4_shell(prefix, dimensions, panel=(0.045, 0.050, 0.055), ears=True, shell=None):
    """Verified outer envelope with neutral recessed panels (see _detail_panels); generic EIA ears unless `ears` is False."""
    w, d, h = dimensions
    f0, r0 = _detail_panels(prefix, w, d, h, panel, 0.05, ears=ears, shell=shell)
    return w, d, h, f0, r0


def _refresh4_drive_grid(prefix, f0, count, cols, width, height, x0, z0, pitch_x, pitch_z):
    """Front carrier cues; every bezel is narrower than its pitch."""
    for index in range(count):
        col, row = index % cols, index // cols
        x, z = x0 + col * pitch_x, z0 - row * pitch_z
        painted_box(f'{prefix}-drive-{index}', (width, 0.0012, height),
                    (x, f0 + 0.0009, z), f'{prefix}-carrier', (0.13, 0.14, 0.15), 0.28)
        painted_box(f'{prefix}-drive-{index}-handle', (width * 0.70, 0.0006, 0.0025),
                    (x, f0 + 0.0003, z - height * 0.28),
                    f'{prefix}-accent', (0.12, 0.42, 0.68), 0.30)


def _refresh4_finish(prefix, filename, camera_y, preview_scale):
    compact_scene_by_material(prefix)
    export_visual_glb(filename)
    if '--preview-sku-refresh4' in sys.argv:
        render_device_preview(f'sku-refresh4-{prefix}.png', camera_y, preview_scale)


def build_sku_refresh4_assets():
    """Six current devices, authored from primary-spec envelopes without booleans."""
    # Supermicro SYS-112C-TN: 12 front bays; optional data NICs are not drawn.
    _w, _d, _h, f0, r0 = _refresh4_shell('supermicro-sys112', (0.437, 0.747, 0.043))
    _refresh4_drive_grid('supermicro-sys112', f0, 12, 12, 0.027, 0.029,
                         -0.172, 0, 0.029, 0)
    for index, z in enumerate((0.010, 0, -0.010)):
        switch_led('supermicro-sys112', f0, 0.188, z)
    _refresh_rear_psus('supermicro-sys112', r0, 2, -0.175, 0.065, 0.032)
    switch_socket('supermicro-sys112', 'supermicro-sys112-bmc', r0, -1, 0.060, 0, 0.0119, 0.0091, True)
    _refresh4_finish('supermicro-sys112', 'brands/supermicro/sys-112c-tn.glb', -0.98, 1.05)

    # Gigabyte R264-S30-AAV1: 12 large drive carriers in a 4x3 field.
    _w, _d, _h, f0, r0 = _refresh4_shell('gigabyte-r264', (0.438, 0.710, 0.0875))
    _refresh4_drive_grid('gigabyte-r264', f0, 12, 4, 0.079, 0.0235,
                         -0.132, 0.027, 0.085, 0.027)
    _refresh_rear_psus('gigabyte-r264', r0, 2, -0.185, 0.060, 0.070)
    switch_socket('gigabyte-r264', 'gigabyte-r264-mlan', r0, -1, 0.050, -0.025, 0.0119, 0.0091, True)
    switch_socket('gigabyte-r264', 'gigabyte-r264-lan', r0, -1, 0.068, -0.025, 0.0119, 0.0091, True)
    _refresh4_finish('gigabyte-r264', 'brands/gigabyte/r264-s30-aav1.glb', -0.94, 1.00)

    # Moxa MDS-G4028-L3-4XGS: bare 296 mm compact chassis (281 mm base + dual power
    # modules), drawn without the optional RK-3U-02 kit because its drawing is
    # not published as readable text. Front per the QIG panel photo: embedded
    # control/uplink block (four SFP+, 2x2) at left, then six vertical 4-port modules.
    _w, _d, _h, f0, r0 = _refresh4_shell('moxa-mds4028', (0.296, 0.16325, 0.115),
                                         (0.11, 0.12, 0.13), ears=False)
    painted_box('moxa-mds4028-control', (0.120, 0.0012, 0.100),
                (-0.088, f0 + 0.0009, 0), 'moxa-mds4028-module', (0.19, 0.21, 0.22), 0.35)
    for index in range(4):
        switch_socket('moxa-mds4028', f'moxa-mds4028-sfpplus-{index}', f0, 1,
                      -0.100 + (index % 2) * 0.030, 0.020 - (index // 2) * 0.040,
                      0.0130, 0.0090, False)
    for module in range(6):
        mx = -0.004 + module * 0.0225
        painted_box(f'moxa-mds4028-module-{module}', (0.0195, 0.0012, 0.100),
                    (mx, f0 + 0.0009, 0), 'moxa-mds4028-module', (0.19, 0.21, 0.22), 0.35)
        for port in range(4):
            switch_socket('moxa-mds4028', f'moxa-mds4028-module-{module}-ge-{port}', f0, 1,
                          mx, 0.036 - port * 0.024, 0.0119, 0.0091, True)
    _refresh_rear_psus('moxa-mds4028', r0, 2, -0.055, 0.075, 0.050)
    _refresh4_finish('moxa-mds4028', 'brands/moxa/mds-g4028-l3-4xgs.glb', -0.42, 0.60)

    # H3C S6530X-48Y8C: 48 SFP28 (2x24) and 8 QSFP28 (2x4).
    _w, _d, _h, f0, r0 = _refresh4_shell('h3c-s6530x', (0.440, 0.400, 0.044))
    for index in range(48):
        col, row = index // 2, index % 2
        switch_socket('h3c-s6530x', f'h3c-s6530x-sfp28-{index}', f0, 1,
                      -0.183 + col * 0.0131, 0.010 - row * 0.020,
                      0.0117, 0.0080, False)
    for index in range(8):
        col, row = index // 2, index % 2
        switch_socket('h3c-s6530x', f'h3c-s6530x-qsfp28-{index}', f0, 1,
                      0.145 + col * 0.0180, 0.010 - row * 0.020,
                      0.0162, 0.0088, False)
    _refresh_rear_psus('h3c-s6530x', r0, 2, 0.125, 0.070, 0.032)
    for index, x in enumerate((-0.155, -0.105, -0.055, -0.005, 0.045)):
        painted_box(f'h3c-s6530x-fan-{index}', (0.043, 0.002, 0.032),
                    (x, r0 - 0.001, 0), 'h3c-s6530x-fan', (0.16, 0.17, 0.18), 0.30)
    _refresh4_finish('h3c-s6530x', 'brands/h3c/s6530x-48y8c.glb', -0.66, 0.76)

    # NetApp AFF A90: 48 front drive slots in a 12x4 field, dual controllers rear.
    _w, _d, _h, f0, r0 = _refresh4_shell('netapp-aff-a90', (0.447, 0.8763, 0.1778),
                                         (0.055, 0.060, 0.065))
    _refresh4_drive_grid('netapp-aff-a90', f0, 48, 12, 0.030, 0.034,
                         -0.172, 0.057, 0.0315, 0.038)
    for controller, z in enumerate((0.047, -0.047)):
        painted_box(f'netapp-aff-a90-controller-{controller}', (0.260, 0.002, 0.075),
                    (0.040, r0 - 0.001, z), 'netapp-aff-a90-controller', (0.12, 0.14, 0.16), 0.30)
        for port in range(2):
            switch_socket('netapp-aff-a90', f'netapp-aff-a90-cluster-{controller}-{port}', r0, -1,
                          -0.030 + port * 0.020, z, 0.0162, 0.0090, False)
        switch_socket('netapp-aff-a90', f'netapp-aff-a90-mgmt-{controller}', r0, -1,
                      0.025, z, 0.0119, 0.0091, True)
    _refresh_rear_psus('netapp-aff-a90', r0, 2, -0.180, 0.075, 0.070)
    _refresh4_finish('netapp-aff-a90', 'brands/netapp/aff-a90.glb', -1.12, 1.18)

    # IBM FlashSystem 5600: 12 narrow EDSFF carriers and two rear node zones.
    _, _, _, f0, r0 = _refresh4_shell('ibm-fs5600', (0.482, 0.876, 0.0427),
                                      (0.060, 0.065, 0.070))
    _refresh4_drive_grid('ibm-fs5600', f0, 12, 12, 0.027, 0.029,
                         -0.172, 0, 0.0312, 0)
    for node, x in enumerate((-0.090, 0.090)):
        painted_box(f'ibm-fs5600-node-{node}', (0.160, 0.002, 0.032),
                    (x, r0 - 0.001, 0), 'ibm-fs5600-node', (0.13, 0.15, 0.17), 0.30)
        for port in range(2):
            switch_socket('ibm-fs5600', f'ibm-fs5600-iscsi-{node}-{port}', r0, -1,
                          x - 0.012 + port * 0.024, 0, 0.0130, 0.0085, False)
    _refresh4_finish('ibm-fs5600', 'brands/ibm/flashsystem-5600.glb', -1.12, 1.16)


def _batch5_finish(prefix, filename, camera_y, preview_scale):
    """Export one neutral, from-scratch batch-5 chassis and optional QA render."""
    compact_scene_by_material(prefix)
    export_visual_glb(filename)
    if '--preview-pack-batch5' in sys.argv:
        render_device_preview(f'pack-batch5-{prefix}.png', camera_y, preview_scale)


def _batch5_outdoor_shell(prefix, dimensions, panel=(0.18, 0.20, 0.22)):
    """Pole-mount enclosure; rear rails are visual mounting cues, not vendor CAD."""
    w, d, h = dimensions
    _refresh4_shell(prefix, dimensions, panel, ears=False)
    for sign in (-1, 1):
        painted_box(f'{prefix}-rear-rail-{sign}', (w * 0.12, 0.018, h * 0.72),
                    (sign * w * 0.28, d / 2 + 0.009, 0),
                    f'{prefix}-mount', (0.28, 0.30, 0.31), 0.45)
    return -d / 2


def build_pack_batch5_assets():
    """Five current vendor devices, using only boxes and published/marked envelopes."""
    # Ceragon IP-50GP: only 1RU is published; width/depth are explicitly UNVERIFIED.
    _, _, _, f0, r0 = _refresh4_shell('ceragon-ip50gp', (0.440, 0.250, 0.044))
    for index in range(6):
        switch_socket('ceragon-ip50gp', f'ceragon-ip50gp-sfpplus-{index}', f0, 1,
                      -0.155 + index * 0.025, 0, 0.0130, 0.0090, False)
    for index in range(2):
        switch_socket('ceragon-ip50gp', f'ceragon-ip50gp-sfp28-{index}', f0, 1,
                      0.020 + index * 0.026, 0, 0.0130, 0.0090, False)
    for index in range(4):
        switch_socket('ceragon-ip50gp', f'ceragon-ip50gp-radio-{index}', f0, 1,
                      0.095 + index * 0.025, 0, 0.0130, 0.0090, False)
    _refresh_rear_psus('ceragon-ip50gp', r0, 2, -0.145, 0.070, 0.032)
    _batch5_finish('ceragon-ip50gp', 'brands/ceragon/ip-50gp.glb', -0.52, 0.62)

    # RADWIN publishes weight but not dimensions; envelope is intentionally approximate.
    f0 = _batch5_outdoor_shell('radwin-jet-duo', (0.300, 0.160, 0.500), (0.78, 0.79, 0.77))
    painted_box('radwin-jet-duo-face', (0.270, 0.0020, 0.440),
                (0, f0 - 0.001, 0), 'radwin-jet-duo-face', (0.72, 0.73, 0.71), 0.55)
    switch_socket('radwin-jet-duo', 'radwin-jet-duo-eth', f0, 1,
                  -0.020, -0.205, 0.0119, 0.0091, True)
    switch_socket('radwin-jet-duo', 'radwin-jet-duo-sfp', f0, 1,
                  0.020, -0.205, 0.0130, 0.0090, False)
    _batch5_finish('radwin-jet-duo', 'brands/radwin/jet-duo-5ghz.glb', -0.82, 1.15)

    # Tarana G2: 621.9 x 482.1 x 153.3 mm W x H x D.
    f0 = _batch5_outdoor_shell('tarana-g2', (0.6219, 0.1533, 0.4821), (0.74, 0.75, 0.73))
    painted_box('tarana-g2-fan', (0.220, 0.016, 0.060),
                (0, 0.1533 / 2 + 0.008, -0.185), 'tarana-g2-fan', (0.22, 0.24, 0.25), 0.40)
    for index, x in enumerate((-0.050, -0.016, 0.018, 0.052)):
        switch_socket('tarana-g2', f'tarana-g2-data-{index}', f0, 1,
                      x, -0.205, 0.0130 if index < 2 else 0.0119, 0.0090, index >= 2)
    _batch5_finish('tarana-g2', 'brands/tarana/g2-base-node.glb', -0.88, 1.18)

    # Mimosa B6x: 167 x 89 x 290 mm W x D x H.
    f0 = _batch5_outdoor_shell('mimosa-b6x', (0.167, 0.089, 0.290), (0.82, 0.82, 0.80))
    painted_box('mimosa-b6x-radio-face', (0.145, 0.0020, 0.250),
                (0, f0 - 0.001, 0), 'mimosa-b6x-face', (0.75, 0.75, 0.73), 0.55)
    for index, x in enumerate((-0.025, 0, 0.025)):
        switch_socket('mimosa-b6x', f'mimosa-b6x-port-{index}', f0, 1,
                      x, -0.122, 0.0130 if index < 2 else 0.0119, 0.0090, index == 2)
    _batch5_finish('mimosa-b6x', 'brands/mimosa/b6x-backhaul.glb', -0.52, 0.75)

    # Sangfor Athena NSF-7500A-I: 2U, 440 x 600 x 89 mm.
    _, _, _, f0, r0 = _refresh4_shell('sangfor-nsf7500', (0.440, 0.600, 0.089),
                                      (0.03, 0.031, 0.034), shell=(0.06, 0.062, 0.066))  # matte black / dark grey
    for index in range(8):
        switch_socket('sangfor-nsf7500', f'sangfor-nsf7500-ge-{index}', f0, 1,
                      -0.165 + index * 0.021, 0.018, 0.0119, 0.0091, True, hook=(index + 1, f'ge-{index + 1}', 'eth'))
        switch_socket('sangfor-nsf7500', f'sangfor-nsf7500-sfp-{index}', f0, 1,
                      -0.165 + index * 0.021, -0.018, 0.0130, 0.0090, False, hook=(index + 9, f'sfp-{index + 1}', 'sfp'))
        switch_led('sangfor-nsf7500', f0, -0.165 + index * 0.021, 0.029, 'green' if index < 2 else 'off')
    for index in range(8):
        switch_socket('sangfor-nsf7500', f'sangfor-nsf7500-sfpplus-{index}', f0, 1,
                      0.025 + index * 0.021, 0, 0.0130, 0.0090, False, hook=(index + 17, f'sfpplus-{index + 1}', 'sfp+'))
    switch_socket('sangfor-nsf7500', 'sangfor-nsf7500-mgmt', f0, 1, -0.195, 0.018, 0.0119, 0.0091, True,
                  hook=(25, 'mgmt-eth0', 'eth'))
    switch_socket('sangfor-nsf7500', 'sangfor-nsf7500-console', f0, 1, -0.195, -0.018, 0.0119, 0.0091, True)
    for z, colour in ((0.030, 'green'), (0.022, 'green'), (0.014, 'amber')):  # PWR / RUN / ALM cue (UNVERIFIED)
        switch_led('sangfor-nsf7500', f0, 0.200, z, colour)
    vent_slots('sangfor-nsf7500', f0 + 0.001, 1, 0.200, -0.018, 0.022, 0.040, 8)
    _refresh_rear_psus('sangfor-nsf7500', r0, 2, -0.160, 0.070, 0.065)
    _batch5_finish('sangfor-nsf7500', 'brands/sangfor/athena-nsf-7500a-i.glb', -0.90, 0.96)


def _batch6_blade(prefix, name, f0, x, width, height=0.076):
    """Blank slot faceplate, 0.2 mm proud of the front panel; sockets sit 0.4 mm
    further out, so no cue shares a plane with the shell or another part."""
    painted_box(f'{prefix}-{name}', (width, 0.0006, height), (x, f0 + 0.0011, 0),
                f'{prefix}-blade', (0.20, 0.22, 0.23), 0.30)


def build_pack_batch6_assets():
    """ZTE ZXA10 C620, 2U: 88.1 x 482.6 x 283.5 mm H x W x D (zte.com.cn, V).

    V: 2 service slots x 16 PON ports and 4 x 10GE/GE uplink per switch/control
    card. UNVERIFIED, so generic: slot order and positions, card widths, socket
    pitch, colours. No logo, photo, CAD or texture; no booleans.
    """
    w, d, h = 0.4826, 0.2835, 0.0881
    _, _, _, f0, r0 = _refresh4_shell('zte-c620', (w, d, h), (0.07, 0.08, 0.09), ears=False)
    for name, x, width in (('svc-1', -0.180, 0.112), ('svc-2', -0.064, 0.112),
                           ('psu-1', 0.040, 0.046), ('psu-2', 0.090, 0.046),
                           ('ctrl-1', 0.1605, 0.050), ('ctrl-2', 0.2145, 0.050)):
        _batch6_blade('zte-c620', name, f0, x, width)
    for card, x0 in enumerate((-0.180, -0.064)):
        for index in range(16):
            col, row = index % 8, index // 8
            switch_socket('zte-c620', f'zte-c620-pon-{card}-{index}', f0, 1,
                          x0 + (col - 3.5) * 0.0125, 0.012 - row * 0.024, 0.0095, 0.0085, False)
    for x in (0.040, 0.090):
        painted_box(f'zte-c620-psu-handle-{x}', (0.030, 0.0006, 0.006), (x, f0 + 0.0003, 0),
                    'zte-c620-handle', (0.10, 0.11, 0.12), 0.25)
    for card, x0 in enumerate((0.1605, 0.2145)):
        for index in range(4):
            col, row = index % 2, index // 2
            switch_socket('zte-c620', f'zte-c620-up-{card}-{index}', f0, 1,
                          x0 + (col - 0.5) * 0.0230, 0.012 - row * 0.024, 0.0134, 0.0085, False)
    _refresh_rear_psus('zte-c620', r0, 2, -0.100, 0.130, 0.036)
    compact_scene_by_material('zte-c620')
    export_visual_glb('brands/zte/zxa10-c620.glb')
    if '--preview-pack-batch6' in sys.argv:
        render_device_preview('pack-batch6-zte-c620.png', -0.62, 0.62)


def _batch7_finish(prefix, filename, camera_y, preview_scale):
    """Export one batch-7 chassis and, when requested, its local QA render."""
    compact_scene_by_material(prefix)
    export_visual_glb(filename)
    if '--preview-pack-batch7' in sys.argv:
        render_device_preview(f'pack-batch7-{prefix}.png', camera_y, preview_scale)


def build_pack_batch7_assets():
    """Seven R1 conversion devices from primary-source envelopes; no booleans."""
    # Netberg Aurora 830: 32 QSFP-DD data cages, four SFP+ management cages,
    # two RJ45 management ports, two PSUs and six fans. Exact offsets are cues.
    _, _, _, f0, r0 = _refresh4_shell('netberg-aurora830', (0.440, 0.650, 0.044))
    switch_grid('netberg-aurora830', 'qsfpdd', f0, 32, -0.205, 0.0195,
                0.0178, 0.0090)
    switch_grid('netberg-aurora830', 'sfpplus', f0, 4, 0.118, 0.0160,
                0.0140, 0.0085)
    for index, x in enumerate((0.172, 0.188)):
        switch_socket('netberg-aurora830', f'mgmt-{index}', f0, 1, x, 0,
                      0.0119, 0.0091, True)
    _refresh_rear_psus('netberg-aurora830', r0, 2, -0.170, 0.075, 0.032)
    for index, x in enumerate((-0.030, 0.010, 0.050, 0.090, 0.130, 0.170)):
        painted_box(f'netberg-aurora830-fan-{index}', (0.032, 0.0025, 0.032),
                    (x, r0 - 0.00175, 0), 'netberg-aurora830-fan',
                    (0.15, 0.16, 0.17), 0.30)
    _batch7_finish('netberg-aurora830', 'brands/netberg/aurora-830.glb', -0.92, 0.78)

    # DrayTek VigorSwitch Q2200x (non-PoE): two banks of eight 2.5GbE and
    # four SFP+ cages. The similar PQ2200xb PoE badge/budget is not modelled.
    _, _, _, f0, r0 = _refresh4_shell('draytek-q2200x', (0.440, 0.205, 0.044),
                                      (0.025, 0.026, 0.028), shell=(0.045, 0.047, 0.05))  # black / dark grey
    switch_grid('draytek-q2200x', '2p5ge', f0, 16, -0.165, 0.0150,
                0.0125, 0.0095, contacts=True, hooks=(1, [f'port{i + 1}' for i in range(16)], 'eth'))
    switch_grid('draytek-q2200x', 'sfpplus', f0, 4, 0.090, 0.0160,
                0.0140, 0.0085, hooks=(17, [f'sfpplus-{i + 1}' for i in range(4)], 'sfp+'))
    switch_socket('draytek-q2200x', 'console', f0, 1, 0.155, 0,
                  0.0119, 0.0091, True)
    for col in range(8):  # per-column link LEDs above the 2.5GbE banks (cue)
        switch_led('draytek-q2200x', f0, -0.165 + col * 0.0150, 0.0172, 'green' if col < 3 else 'off')
    for z, colour in ((0.008, 'green'), (-0.008, 'green')):  # PWR / SYS
        switch_led('draytek-q2200x', f0, 0.190, z, colour)
    vent_slots('draytek-q2200x', r0 - 0.001, -1, 0.060, 0, 0.150, 0.026, 6)
    switch_inlet('draytek-q2200x', r0, -0.170)
    _batch7_finish('draytek-q2200x', 'brands/draytek/vigorswitch-q2200x.glb', -0.48, 0.56)

    # WatchGuard Firebox M695: shared family envelope, denser M695 port mix.
    _, _, _, f0, r0 = _refresh4_shell('watchguard-m695', (0.310, 0.440, 0.044))
    switch_grid('watchguard-m695', '2p5ge', f0, 12, -0.135, 0.0142,
                0.0119, 0.0091, contacts=True)
    switch_grid('watchguard-m695', '10ge-rj45', f0, 2, -0.035, 0.0142,
                0.0119, 0.0091, contacts=True)
    switch_grid('watchguard-m695', 'sfp', f0, 4, 0.010, 0.0152,
                0.0134, 0.0085)
    switch_grid('watchguard-m695', 'sfpplus', f0, 4, 0.070, 0.0152,
                0.0134, 0.0085)
    _refresh_rear_psus('watchguard-m695', r0, 2, -0.080, 0.075, 0.032)
    _batch7_finish('watchguard-m695', 'brands/watchguard/firebox-m695.glb', -0.68, 0.58)

    # RUCKUS R770: square ceiling AP radome; service ports are on the underside.
    clear_scene()
    w, d, h = 0.233, 0.233, 0.059
    f0 = -d / 2
    painted_box('ruckus-r770-radome', (w, d - 0.006, h), (0, 0, 0),
                'ruckus-r770-case', (0.82, 0.83, 0.80), 0.08)
    painted_box('ruckus-r770-underpanel', (w - 0.018, 0.003, h - 0.012),
                (0, f0 + 0.0015, 0), 'ruckus-r770-panel', (0.19, 0.20, 0.21), 0.18)
    switch_socket('ruckus-r770', 'multigig-poe', f0, 1, -0.022, 0,
                  0.0119, 0.0091, True)
    switch_socket('ruckus-r770', 'gigabit', f0, 1, 0.022, 0,
                  0.0119, 0.0091, True)
    _batch7_finish('ruckus-r770', 'brands/ruckus/r770.glb', -0.46, 0.36)

    # Moxa EDR-G9010-VPN-2MGSFP: upright DIN enclosure, no rack ears.
    _, _, _, f0, r0 = _refresh4_shell('moxa-edr-g9010', (0.058, 0.105, 0.135),
                                      (0.12, 0.13, 0.14), ears=False)
    for index in range(8):
        col, row = divmod(index, 4)
        switch_socket('moxa-edr-g9010', f'ge-{index}', f0, 1,
                      -0.014 + col * 0.028, 0.041 - row * 0.024,
                      0.0110, 0.0090, True)
    for index, z in enumerate((-0.039, -0.057)):
        switch_socket('moxa-edr-g9010', f'mgsfp-{index}', f0, 1, 0, z,
                      0.0130, 0.0090, False)
    painted_box('moxa-edr-g9010-din-clip', (0.030, 0.008, 0.050),
                (0, r0 + 0.004, 0), 'moxa-edr-g9010-clip', (0.28, 0.30, 0.31), 0.45)
    _batch7_finish('moxa-edr-g9010', 'brands/moxa/edr-g9010-vpn-2mgsfp.glb', -0.31, 0.30)

    # Ericsson Router 6671: three published front data-port groups.
    _, _, _, f0, r0 = _refresh4_shell('ericsson-router6671', (0.444, 0.250, 0.044),
                                      (0.085, 0.088, 0.092), shell=(0.12, 0.125, 0.13))  # dark grey (RC4 r2 feedback)
    switch_grid('ericsson-router6671', 'sfp28', f0, 12, -0.185, 0.0152,
                0.0134, 0.0085, hooks=(1, [f'sfp28-{i + 1}' for i in range(12)], 'sfp28'))
    switch_grid('ericsson-router6671', 'sfpplus', f0, 4, -0.075, 0.0152,
                0.0134, 0.0085, hooks=(13, [f'sfpplus-{i + 1}' for i in range(4)], 'sfp+'))
    switch_grid('ericsson-router6671', 'combo', f0, 4, 0.005, 0.0152,
                0.0134, 0.0085, hooks=(17, [f'combo-{i + 1}' for i in range(4)], 'sfp'))
    for x, colour in ((0.110, 'green'), (0.122, 'green'), (0.134, 'amber')):  # PWR / STATUS / FAULT cue (UNVERIFIED)
        switch_led('ericsson-router6671', f0, x, 0, colour)
    vent_slots('ericsson-router6671', f0 + 0.001, 1, 0.185, 0, 0.040, 0.030, 6, axis='z')  # front intake cue
    for index, x in enumerate((0.050, 0.100, 0.150)):  # rear fan grilles: hub + perforated ring as slots
        painted_box(f'ericsson-router6671-fan-{index}', (0.036, 0.0025, 0.034), (x, r0 - 0.001 + 0.0006, 0),
                    'ericsson-router6671-fan', (0.15, 0.16, 0.17), 0.30)
        vent_slots('ericsson-router6671', r0 - 0.001 + 0.0019, -1, x, 0, 0.030, 0.028, 7)
    _batch7_finish('ericsson-router6671', 'brands/ericsson/router-6671.glb', -0.52, 0.58)


def build_refresh_server(name, filename, dimensions, source, accent, preview_scale=0.55):
    """Build a 24-bay 2U successor without vendor artwork or unsourced detail.

    Exact bay pitch, control offsets and rear zoning are proportional cues.
    """
    clear_scene()
    w, d, h = dimensions
    f0, r0 = -d / 2, d / 2
    steel, panel = (0.39, 0.41, 0.42), (0.045, 0.050, 0.055)
    carrier, shadow = (0.13, 0.14, 0.15), (0.003, 0.004, 0.005)

    painted_box(f'{name}-shell', (w, d - 0.006, h), (0, 0, 0),
                f'{name}-steel', steel, 0.52)
    painted_box(f'{name}-front-panel', (w, 0.002, h), (0, f0 + 0.002, 0),
                f'{name}-panel', panel, 0.22)
    painted_box(f'{name}-rear-panel', (w, 0.002, h), (0, r0 - 0.002, 0),
                f'{name}-panel', panel, 0.22)
    ear_w = (0.4826 - w) / 2
    for sign, side in ((-1, 'left'), (1, 'right')):
        painted_box(f'{name}-{side}-ear', (ear_w, 0.003, h),
                    (sign * (w / 2 + ear_w / 2), f0 + 0.0015, 0),
                    f'{name}-panel', panel, 0.22)

    drive_left, drive_right = -w / 2 + 0.010, w / 2 - 0.055
    pitch_x = (drive_right - drive_left) / 8
    for col in range(8):
        for row, z in enumerate((0.027, 0, -0.027)):
            bay = col * 3 + row
            x = drive_left + (col + 0.5) * pitch_x
            painted_box(f'{name}-bay-{bay}', (pitch_x * 0.86, 0.0012, 0.021),
                        (x, f0 + 0.0009, z), f'{name}-carrier', carrier, 0.28)
            painted_box(f'{name}-bay-{bay}-handle', (pitch_x * 0.62, 0.0006, 0.003),
                        (x, f0 + 0.0003, z - 0.006), f'{name}-accent', accent, 0.30)
    for index, z in enumerate((0.025, 0.010, -0.005)):
        painted_box(f'{name}-control-{index}', (0.003, 0.0006, 0.003),
                    (w / 2 - 0.027, f0 + 0.0003, z), f'{name}-accent', accent)
    for index, z in enumerate((-0.020, -0.034)):
        painted_box(f'{name}-front-usb-{index}', (0.012, 0.0010, 0.006),
                    (w / 2 - 0.027, f0 + 0.0009, z), f'{name}-shadow', shadow)

    for index, x in enumerate((-w / 2 + 0.042, -w / 2 + 0.098), 1):
        painted_box(f'{name}-psu-{index}', (0.050, 0.0025, 0.072),
                    (x, r0 - 0.00175, 0), f'{name}-psu', (0.18, 0.19, 0.20), 0.42)
        painted_box(f'{name}-psu-{index}-inlet', (0.023, 0.0006, 0.018),
                    (x, r0 - 0.0003, -0.018), f'{name}-shadow', shadow)
    for col, x in enumerate((-0.025, 0.055, 0.135, 0.195)):
        for row, z in enumerate((0.024, 0, -0.024)):
            painted_box(f'{name}-slot-{col}-{row}', (0.065, 0.0020, 0.015),
                        (x, r0 - 0.001, z), f'{name}-carrier', carrier, 0.30)
    painted_box(f'{name}-mgmt', (0.013, 0.0010, 0.010),
                (-0.155, r0 - 0.0009, 0.025), f'{name}-accent', accent, 0.30)

    compact_scene_by_material(name)
    export_visual_glb(filename)
    if '--preview-sku-refresh2' in sys.argv:
        render_device_preview(f'sku-refresh2-{name}.png', -2.5, preview_scale)
    print('source', source)


def build_sku_refresh2_assets():
    build_refresh_server(
        'inspur-nf5280g7', 'brands/inspur/nf5280g7.glb',
        (0.435, 0.800, 0.087), 'https://en.ieisystem.com/product/server/11232.html',
        (0.10, 0.38, 0.72),
    )
    build_refresh_server(
        'qct-d55q-2u', 'brands/qct/d55q-2u.glb',
        (0.447, 0.780, 0.0875),
        'https://www.qct.io/product/index/Server/rackmount-server/2U-Rackmount-Server/QuantaGridD55Q-2U',
        (0.10, 0.55, 0.38),
    )
    build_refresh_server(
        'wiwynn-sv328r', 'brands/wiwynn/sv328r.glb',
        (0.438, 0.7702, 0.087), 'https://www.wiwynn.com/products/19-inch/sv328r',
        (0.16, 0.43, 0.70), 0.62,
    )


def build_ruijie_rg_nbr6215_e():
    """Ruijie Reyee RG-NBR6215-E 1U security router from primary guides.

    V: 440 x 200 x 43.6 mm; front LED/reset/console/USB, eight copper ports,
    SFP+/SFP; rear AC/switch/SATA/blanks/ground:
      https://eo-sgp-cos.ruijie.com/Document/pdf/2024/1/17/Ruijie%20Reyee%20RG-NBR-E%20Series%20Routers%20Hardware%20Installation%20and%20Reference%20Guide%20V1.2.pdf
    Copper interface name-to-position mapping and exact offsets are
    UNVERIFIED. No logo, text, CAD, photo or texture.
    """
    w, d, h = 0.440, 0.200, 0.0436
    steel, panel = (0.36, 0.38, 0.39), (0.075, 0.080, 0.085)
    nickel, shadow = (0.38, 0.40, 0.41), (0.004, 0.005, 0.006)
    green, orange = (0.20, 0.68, 0.30), (0.92, 0.38, 0.06)
    f0, r0 = _detail_panels('nbr6215', w, d, h, panel, 0.05, shell=(0.05, 0.052, 0.056))  # dark chassis, recessed panels

    for index, z in enumerate((0.010, 0, -0.010)):
        painted_box(f'nbr6215-status-led-{index}', (0.0026, 0.0006, 0.0026),
                    (-0.204, f0 + 0.0003, z), 'nbr6215-led-green', green)
    painted_cylinder('nbr6215-reset', 0.0016, 0.0010,
                     (-0.188, f0 + 0.0005, 0), 'nbr6215-shadow', shadow)
    key_hook('reset', -0.188, f0, 0)

    def socket(name, x, z, width=0.012, height=0.009, kind='rj45', hook=None):
        switch_socket('nbr6215', name, f0, 1, x, z, width, height, kind=kind, hook=hook)

    socket('nbr6215-console', -0.170, 0)
    for index, z in enumerate((0.007, -0.007)):
        socket(f'nbr6215-usb-{index}', -0.150, z, 0.014, 0.008, 'usb')
    rj45_xs = [-0.115 + index * 0.029 for index in range(8)]
    for index, x in enumerate(rj45_xs):
        names = ['wan0', 'lan0'] + [f'ge{n}' for n in range(1, 7)]  # pack order; copper name-to-socket walk UNVERIFIED
        socket(f'nbr6215-copper-{index}', x, -0.003, hook=(index + 1, names[index], 'eth'))
        painted_box(f'nbr6215-link-{index}', (0.0023, 0.0006, 0.0023),
                    (x - 0.002, f0 + 0.0003, 0.012), 'nbr6215-led-green', green)
        painted_box(f'nbr6215-speed-{index}', (0.0023, 0.0006, 0.0023),
                    (x + 0.002, f0 + 0.0003, 0.012), 'nbr6215-led-orange', orange)
    socket('nbr6215-sfpplus', 0.130, -0.003, 0.014, 0.0085, 'sfp', (10, 'sfpplus0', 'sfp'))  # pack: SFP then SFP+
    socket('nbr6215-sfp', 0.149, -0.003, 0.014, 0.0085, 'sfp', (9, 'sfp0', 'sfp'))

    painted_box('nbr6215-rear-ac', (0.028, 0.0025, 0.020),
                (-0.195, r0 - 0.00175, 0), 'nbr6215-shadow', shadow)
    painted_box('nbr6215-rear-rocker', (0.015, 0.0020, 0.018),
                (-0.165, r0 - 0.001, 0), 'nbr6215-button', (0.16, 0.17, 0.18), 0.25)
    key_hook('power', -0.165, r0, 0, 0.015)
    painted_box('nbr6215-sata-slot', (0.090, 0.0020, 0.030),
                (-0.090, r0 - 0.001, 0), 'nbr6215-slot', (0.20, 0.21, 0.22), 0.35)
    for index, x in enumerate((0.015, 0.095)):
        painted_box(f'nbr6215-rear-blank-{index}', (0.070, 0.0020, 0.030),
                    (x, r0 - 0.001, 0), 'nbr6215-steel', steel, 0.46)
    vent_slots('nbr6215', r0 - 0.001, -1, 0.170, 0, 0.040, 0.030, 6, axis='z')  # rear exhaust cue
    painted_cylinder('nbr6215-ground', 0.0035, 0.0025,
                     (0.207, r0 - 0.00125, 0), 'nbr6215-nickel', nickel, 0.52)

    compact_scene_by_material('nbr6215')
    export_visual_glb('brands/ruijie/rg-nbr6215-e.glb')
    if '--preview-ruijie-nbr6215' in sys.argv:
        render_device_preview('ruijie-nbr6215-front-ports.png', -0.55, 0.54)
        render_device_preview('ruijie-nbr6215-rear-ports.png', 0.55, 0.54)


def build_baicells_neutrino430():
    """Baicells Neutrino430 indoor eNodeB from primary installation data.

    V: 220 x 220 x 48 mm; four face indicators ordered PWR/CELL2/CELL1/ALM;
    one edge strip ordered 12V DC, GPS SMA, WAN/PoE+ and OPT SFP:
      https://www.baicells.com/hubfs/Baicells%20Neutrino430%20Indoor%20eNB%20Installation%20Guide-BaiBLQ_5.0.x-01-1.pdf
    Which physical edge carries the strip and passive-cooling interpretation
    remain UNVERIFIED. No logo, text, CAD, photo or texture.
    """
    clear_scene()
    w, d, h = 0.220, 0.220, 0.048
    f0 = -d / 2
    case, panel = (0.76, 0.77, 0.75), (0.18, 0.19, 0.19)
    nickel, shadow = (0.38, 0.40, 0.41), (0.004, 0.005, 0.006)
    green, red = (0.20, 0.68, 0.30), (0.76, 0.10, 0.08)

    painted_box('neutrino430-shell', (w - 0.002, d - 0.002, h),
                (0, 0, 0), 'neutrino430-case', case, 0.08)
    # Round vented-face cue is visual observation only; it sits proud of the
    # top plane so no coplanar faces can z-fight into shards.
    painted_cylinder('neutrino430-round-face', 0.082, 0.0008,
                     (0, -0.010, h / 2 + 0.0004), 'neutrino430-panel', panel, 0.12)
    # The cylinder helper points along Y; rotate this top-face cue after creation.
    face = bpy.context.object
    face.rotation_euler = (math.pi / 2, 0, 0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    for index, x in enumerate((-0.018, -0.006, 0.006, 0.018)):
        painted_box(f'neutrino430-led-{index}', (0.004, 0.006, 0.0006),
                    (x, -0.078, h / 2 + 0.0003),
                    'neutrino430-led-red' if index == 3 else 'neutrino430-led-green',
                    red if index == 3 else green)

    # One thin edge is selected as the authored edge-strip orientation; the
    # source verifies order but not which edge relative to the LED face.
    painted_box('neutrino430-edge-panel', (0.150, 0.002, h - 0.010),
                (0.020, f0 + 0.002, 0), 'neutrino430-panel', panel, 0.12)
    painted_cylinder('neutrino430-dc-in', 0.005, 0.0012,
                     (-0.035, f0 + 0.0006, 0), 'neutrino430-shadow', shadow)
    painted_cylinder('neutrino430-gps-sma', 0.004, 0.0016,
                     (-0.012, f0 + 0.0008, 0), 'neutrino430-nickel', nickel, 0.52)
    # RC4 round 3: WAN/PoE+ and OPT as real cavities with pack-order hooks (wan-poe, opt).
    switch_socket('neutrino430', 'neutrino430-wan-poe', f0, 1, 0.018, 0, 0.012, 0.009, kind='rj45', hook=(1, 'wan-poe', 'eth'))
    switch_socket('neutrino430', 'neutrino430-opt-sfp', f0, 1, 0.050, 0, 0.014, 0.0085, kind='sfp', hook=(2, 'opt', 'sfp'))
    # Verified two-part mounting system, represented by a neutral back plate.
    painted_box('neutrino430-mount-plate', (0.130, 0.130, 0.002),
                (0, 0, -h / 2 + 0.001), 'neutrino430-mount', (0.52, 0.53, 0.52), 0.30)

    compact_scene_by_material('neutrino430')
    export_visual_glb('brands/baicells/neutrino430.glb')
    if '--preview-baicells-neutrino430' in sys.argv:
        render_device_preview('baicells-neutrino430-edge-ports.png', -0.38, 0.29)
        render_device_preview('baicells-neutrino430-rear.png', 0.38, 0.29)


# ─── Passive rack infrastructure pack (Batch C3) ────────────────────────────
# Dimensions and capacity come from the primary-source URLs preserved on each
# device in network/devices/packs/passive/devices/passive.json. Geometry is
# authored here from scratch; no logo, image, CAD, texture, or vendor artwork
# is imported. Front-panel offsets are identification cues from official
# imagery, not measurement claims. Every cue sits proud of the shell so there
# are no coplanar faces, and this slice deliberately uses no booleans.

def passive_rack_ears(prefix, body_w, depth, height, material, rgb):
    ear_w = (0.4826 - body_w) / 2
    if ear_w <= 0:
        return
    front_y = -depth / 2 - 0.0015
    for sign, side in ((-1, 'left'), (1, 'right')):
        painted_box(f'{prefix}-{side}-ear', (ear_w, 0.003, height),
                    (sign * (body_w / 2 + ear_w / 2), front_y, 0),
                    material, rgb, 0.45)


def build_panduit_patch_panel(sku, ports, height):
    """Panduit patch panel (24 or 48 ports): recessed steel face with real RJ45 jack cavities, `port_NNN` hooks in pack
    order and a write-on label strip per row. The 29.6 mm depth is the drawing's unlabeled axis, used as a cue only."""
    body_w, depth = 0.437, 0.0296
    f0, _ = _detail_panels(sku, body_w, depth, height, (0.03, 0.031, 0.033), 0.05, shell=(0.035, 0.036, 0.038), vents=False)  # black
    rows = 1 if ports == 24 else 2
    columns, pitch = ports // rows, 0.0148
    zs = [0.0] if rows == 1 else [0.018, -0.018]
    for z in zs:
        painted_box(f'{sku}-label-{z}', (columns * pitch, 0.0004, 0.0042), (0, f0 + 0.0006, z + 0.0085),
                    f'{sku}-label', (0.82, 0.83, 0.80))
    _passive_ports(sku, f0, [(c - (columns - 1) / 2) * pitch for c in range(columns)], zs, 0.0118, 0.0094,
                   'rj45', 'port{n}', 'eth')
    compact_scene_by_material(sku)
    export_visual_glb(f'brands/passive/{sku}.glb')
    if '--render-passive' in sys.argv:
        render_device_preview(f'passive-{sku}.png', -0.60)


def _passive_ports(prefix, f0, xs, z_rows, width, height, kind, fmt, ptype, first=1):
    """A port field of real cavities with `port_NNN` hooks in pack order (left to right, then rows top to bottom)."""
    n = first
    for z in z_rows:
        for x in xs:
            switch_socket(prefix, f'{prefix}-port-{n}', f0, 1, x, z, width, height, kind=kind,
                          hook=(n, fmt.format(n=n - first + 1), ptype))
            n += 1
    return n


def build_corning_cch_01u():
    """Corning CCH-01U closet connector housing, 1U: envelope 437 (body) x 433 x 47.11 mm (V, ecatalog.corning.com).

    Two CCH panel positions (V); the pack lists 24 fiber ports, drawn as 12 LC duplex adapters per panel (adapter type
    and per-panel split UNVERIFIED, authored). Sliding-drawer front with its seam and pull; no vents, no LEDs (passive)."""
    sku, body_w, depth, height = 'corning-cch-01u', 0.437, 0.433, 0.04711
    f0, _ = _detail_panels(sku, body_w, depth, height, (0.04, 0.042, 0.045), 0.05, shell=(0.05, 0.052, 0.055), vents=False)  # black / dark
    face = f0 + 0.001
    for index, x in enumerate((-0.105, 0.105), start=1):
        painted_box(f'{sku}-panel-{index}', (0.188, 0.0006, 0.031), (x, face - 0.0002, 0.002), f'{sku}-cch-panel', (0.16, 0.17, 0.18), 0.2)
        for sx in (x - 0.088, x + 0.088):  # panel push-pin fasteners
            painted_cylinder(f'{sku}-pin', 0.0022, 0.0012, (sx, face - 0.0008, 0.002), f'{sku}-pin', (0.02, 0.02, 0.02))
    _passive_ports(sku, f0, [x0 + 0.0125 * c for x0 in (-0.174, 0.036) for c in range(12)], [0.002], 0.0098, 0.0128,
                   'lc', 'fiber-port{n}', 'fiber-port')
    painted_box(f'{sku}-drawer-seam', (body_w - 0.006, 0.0004, 0.0006), (0, face - 0.0003, -0.0175), f'{sku}-shadow', _SW_SHADOW)
    painted_box(f'{sku}-drawer-pull', (0.070, 0.004, 0.006), (0, f0 - 0.0005, -0.0195), f'{sku}-handle', (0.55, 0.58, 0.60), 0.65)
    compact_scene_by_material(sku)
    export_visual_glb(f'brands/passive/{sku}.glb')
    if '--render-passive' in sys.argv:
        render_device_preview(f'passive-{sku}.png', -0.72)


def build_hubersuhner_lisa_1u():
    """HUBER+SUHNER LISA chassis right 1U (85109680): 437 (body) x 264 x 43.6 mm (V, hubersuhner.com shop page).

    Two cassette positions (V) holding the pack's 36 LC duplex maximum as 18 adapters per cassette (installed
    inventory UNVERIFIED, authored), each cassette with its orange latch; no vents, no LEDs (passive)."""
    sku, body_w, depth, height = 'hubersuhner-lisa-1u-right', 0.437, 0.264, 0.0436
    f0, _ = _detail_panels(sku, body_w, depth, height, (0.05, 0.052, 0.055), 0.05, shell=(0.06, 0.062, 0.066), vents=False)  # dark
    face = f0 + 0.001
    for index, x in enumerate((-0.102, 0.102), start=1):
        painted_box(f'{sku}-cassette-{index}', (0.184, 0.0006, 0.030), (x, face - 0.0002, 0), f'{sku}-cassette', (0.16, 0.18, 0.19), 0.25)
        painted_box(f'{sku}-cassette-{index}-latch', (0.008, 0.0035, 0.014), (x + 0.086, f0 - 0.0007, 0), f'{sku}-latch', (0.78, 0.42, 0.10))
    _passive_ports(sku, f0, [x0 + 0.0094 * c for x0 in (-0.186, 0.018) for c in range(18)], [0.0], 0.0082, 0.0136,
                   'lc', 'lc-duplex{n}', 'lc')
    compact_scene_by_material(sku)
    export_visual_glb(f'brands/passive/{sku}.glb')
    if '--render-passive' in sys.argv:
        render_device_preview(f'passive-{sku}.png', -0.64)


def _c13_receptacle(prefix, name, f0, x, z, hook):
    """IEC 60320 C13 receptacle: keyed opening (chamfered upper corners), three contact slots, moulded surround."""
    face = f0 + 0.001
    painted_box(f'{name}-surround', (0.030, 0.0012, 0.026), (x, face - 0.0006, z), f'{prefix}-socket', (0.015, 0.018, 0.022))
    switch_socket(prefix, name, f0, 1, x, z, 0.0244, 0.0151, kind='c13', hook=hook)
    for sx in (-1, 1):  # key chamfers fill the upper corners of the rectangular cavity
        painted_box(f'{name}-key', (0.0040, _FACE_RECESS + 0.001, 0.0040), (x + sx * 0.0102, f0 + (0.001 - _FACE_RECESS) / 2, z + 0.0055),
                    f'{prefix}-cavity', _SW_CAVITY)
    for dx, dz, w, h in ((-0.0069, -0.0012, 0.0020, 0.0060), (0.0069, -0.0012, 0.0020, 0.0060), (0, 0.0035, 0.0060, 0.0020)):
        painted_box(f'{name}-pin', (w, 0.0004, h), (x + dx, f0 + 0.001 - 0.0009, z + dz), f'{prefix}-pinhole', (0.0, 0.0, 0.0))


def build_rittal_pdu_7955_255():
    """Rittal PDU metered 1U (DK 7955.255): 440 x 135 x 44 mm (V). 8 C13 outlets + C20 input (pack V); OLED display
    with status LEDs; outlet pitch, display position and LED colours are authored cues."""
    sku, body_w, depth, height = 'rittal-pdu-7955-255', 0.440, 0.135, 0.044
    f0, r0 = _detail_panels(sku, body_w, depth, height, (0.05, 0.052, 0.056), 0.05, vents=False)  # housing colour per model unverified: matte dark
    for index in range(8):
        _c13_receptacle(sku, f'{sku}-c13-{index + 1}', f0, -0.151 + index * 0.043, 0, (index + 1, f'outlet{index + 1}', 'c13'))
    painted_box(f'{sku}-oled-bezel', (0.043, 0.0012, 0.026), (0.187, f0 + 0.001 - 0.0006, 0), f'{sku}-socket', (0.015, 0.018, 0.022))
    painted_box(f'{sku}-oled', (0.034, 0.0004, 0.016), (0.187, f0 + 0.001 - 0.0014, 0.002), f'{sku}-screen', (0.12, 0.52, 0.62))
    screen = bpy.data.objects.new('scr_main', None)
    screen.location = (0.187, f0 - 0.0008, 0.002)
    screen['kind'], screen['w_mm'], screen['h_mm'] = 'oled', 34.0, 16.0
    bpy.context.scene.collection.objects.link(screen)
    led_dot(sku, f0 + 0.001 - 0.0012, 1, 0.176, -0.010, 'green', 0.0018)
    led_dot(sku, f0 + 0.001 - 0.0012, 1, 0.183, -0.010, 'off', 0.0018)
    switch_socket(sku, f'{sku}-c20-in', r0, -1, 0.150, 0, 0.0300, 0.0175, kind='c20', hook=(9, 'input1', 'c20'))
    compact_scene_by_material(sku)
    export_visual_glb(f'brands/passive/{sku}.glb')
    if '--render-passive' in sys.argv:
        render_device_preview(f'passive-{sku}.png', -0.58)


def build_panduit_wmpfse():
    """Panduit PatchLink WMPFSE: 483 x 44 mm, 94 mm deep, 76 mm (3 in) of it in front of the rail (sheets 111759616 and RKSP154).
    Drawn with its two-way hinged cover taken off, so the leads inside show. Finger count, widths and wall thicknesses are not
    in the sheets: proportions of the product photo. The shade inside the channel is baked in as vertex colour."""
    clear_scene()
    sku, front, height = 'panduit-wmpfse', 0.076, 0.044
    black = (0.021, 0.0225, 0.0245)

    def part(name, dims, at, edge=0.0007):
        obj = bevelled(f'{sku}-{name}', dims, at, black, edge, 2)
        attr = obj.data.color_attributes['Col'].data
        for loop in obj.data.loops:  # the deeper in the channel, the less light: from the back plate out to the tips
            x, y, z = obj.data.vertices[loop.vertex_index].co
            open_to = 1.0 if y > 0.0001 or abs(x) > 0.2195 else min(1.0, max(0.0, -y / front)) if abs(z) < height / 2 - 0.0003 else 0.55 + 0.45 * min(1.0, -y / front)
            attr[loop.index].color = (*(c * (0.38 + 0.62 * open_to) for c in black), 1)
        return paint(obj, f'{sku}-case', (1, 1, 1))
    part('plate', (0.483, 0.003, height), (0, 0.0015, 0), 0.0011)
    part('rear', (0.43, 0.015, 0.03), (0, 0.0105, 0))
    part('rib', (0.43, 0.0012, 0.0016), (0, -0.0004, 0), 0.0003)
    for index in range(12):
        x = -0.198 + index * 0.036
        for side in (-1, 1):
            z = side * (height / 2 - 0.0013)
            part(f'finger-{index}-{side}', (0.012, front - 0.003, 0.0026), (x, -(front - 0.003) / 2, z), 0.0009)
            part(f'foot-{index}-{side}', (0.0165, 0.004, 0.0026), (x, -0.0015, z), 0.001)
            part(f'tip-{index}-{side}', (0.021, 0.0045, 0.0026), (x, -front + 0.00225, z), 0.0011)
            part(f'lip-{index}-{side}', (0.021, 0.0026, 0.007), (x, -front + 0.0013, z - side * 0.0035), 0.0011)
    for side in (-1, 1):
        for z in (-0.0159, 0.0159):
            painted_cylinder(f'{sku}-washer-{side}-{z}', 0.0046, 0.0008, (side * 0.2325, -0.0004, z), f'{sku}-screw-slot', (0.02, 0.02, 0.022))
            painted_cylinder(f'{sku}-screw-{side}-{z}', 0.0036, 0.0022, (side * 0.2325, -0.0015, z), f'{sku}-screw', (0.30, 0.31, 0.32), 0.9)
            for w, h in ((0.0036, 0.0009), (0.0009, 0.0036)):  # cross recess
                painted_box(f'{sku}-slot-{side}-{z}-{w}', (w, 0.0003, h), (side * 0.2325, -0.0027, z), f'{sku}-screw-slot', (0.02, 0.02, 0.022))
    compact_scene_by_material(sku)
    export_visual_glb('brands/passive/panduit-wmpfse.glb')
    if '--render-passive' in sys.argv:
        render_device_preview(f'passive-{sku}.png', -0.60)


def build_passive_assets():
    build_panduit_patch_panel('panduit-dp246x88tgy', 24, 0.0437)
    build_panduit_patch_panel('panduit-dp48688tgy', 48, 0.0881)
    build_corning_cch_01u()
    build_hubersuhner_lisa_1u()
    build_rittal_pdu_7955_255()
    build_panduit_wmpfse()


# ─── RJ-11/RJ-14 (6P6C) voice/FXS jack cage shell (Sesi port-fxs) ──────────
# 6-position modular connector is physically SMALLER than the 8-position
# 8P8C/RJ45 above and NOT interchangeable with it (keputusan Surya
# 2026-09-06) -- ONU voice/FXS ports must render as their own shape, not a
# mispainted rj45. Opening width 9.85mm / height 6.60mm: Wikipedia "Modular
# connector" typical-dimensions table (en.wikipedia.org/wiki/Modular_connector,
# citing ANSI/TIA-1096-A + ISO 8877), cross-checked against that same
# table's 8P8C row (11.68mm width) which matches this file's own
# already-used RJ45 body width exactly. This supersedes the lower-confidence
# 9.65mm figure in docs/design/24-DEVICE-PHYSICAL-SPEC.md's RJ11 section,
# which that doc itself flags as "low-confidence -- angka dari ingatan umum
# industri, TIDAK diverifikasi". Depth (13.7mm) is NOT independently
# sourced -- derived by scaling the RJ45 8P8C body length above (16.25mm) by
# the same width ratio (9.85/11.68); kept shallow like the LC/SFP cages
# purely for visual proportion, not a literal cage-depth claim.
def build_rj11_cage():
    clear_scene()
    wall = 0.0005
    w, h, depth = 0.00985, 0.0066, 0.0137
    outer = box('rj11-cage-outer', w + 2 * wall, h + 2 * wall, depth, 0.0)
    inner = box('rj11-cage-inner', w, h, depth + 0.002, 0.001)
    mod = outer.modifiers.new('cut', 'BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.object = inner
    bpy.context.view_layer.objects.active = outer
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)
    outer.name = 'rj11-cage'
    add_material(outer, 'rj11-jack-housing', (0.09, 0.09, 0.1))
    export_glb(outer, 'cage-rj11.glb')


# ─── Outdoor NEMA cabinet (Slice 5, V — Rittal TS 8 Type 3R SKU 8608548, ────
# rittal.com product page). 600(W) x 800(D) x 2000(H) mm — matches backend
# RackEnclosureProfile['outdoor-nema'] in schemas.py and
# RACK_SPECS['outdoor-nema'] in rack3d.ts; keep all three in sync.
# Modelled as a thin-walled shell (same boolean-shell technique as the SFP/
# QSFP/RJ11 cages above) plus a shallow door insert + handle on the front
# (+Y) face for readability — ponytail: the simplest shape that still reads
# as "outdoor cabinet" instead of a plain crate. No vents/hinges/lock
# modelled (decorative trim, not dimension-sourced, not load-bearing for
# identification). Origin at the BASE centre — see module docstring.
def build_cabinet_outdoor():
    clear_scene()
    w, d, h = 0.6, 0.8, 2.0
    wall = 0.01  # 10mm sheet-metal wall — proportional/decorative, not vendor-specified
    outer = box('cabinet-outer', w, d, h, h)
    inner = box('cabinet-inner', w - 2 * wall, d - 2 * wall, h - 2 * wall, h - wall)
    mod = outer.modifiers.new('cut', 'BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.object = inner
    bpy.context.view_layer.objects.active = outer
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)
    outer.name = 'cabinet-shell'

    door_w, door_h, door_t = w - 0.1, h - 0.2, 0.006
    bpy.ops.mesh.primitive_cube_add(size=1)
    door = bpy.context.object
    door.name = 'cabinet-door'
    door.scale = (door_w, door_t, door_h)
    door.location = (0, d / 2 + door_t / 2, h / 2)
    bpy.ops.object.transform_apply(location=True, scale=True)

    handle_w, handle_d, handle_h = 0.02, 0.03, 0.25
    bpy.ops.mesh.primitive_cube_add(size=1)
    handle = bpy.context.object
    handle.name = 'cabinet-handle'
    handle.scale = (handle_w, handle_d, handle_h)
    handle.location = (door_w / 2 - 0.05, d / 2 + door_t + handle_d / 2, h / 2)
    bpy.ops.object.transform_apply(location=True, scale=True)

    obj = join([outer, door, handle], 'cabinet-outdoor-nema')
    add_material(obj, 'cabinet-steel', (0.275, 0.282, 0.247))  # matches RACK_SPECS frame 0x46483f
    export_glb(obj, 'cabinet-outdoor.glb')


# ─── Room equipment (front = Blender -Y, origin on the floor under the middle) ─────────────────────────────────────────
# Generic cabinets with everyday proportions, not models of a vendor's product: their size is what the room plan reserves.
STEEL, DARK_STEEL, GRILLE, FAN = (0.62, 0.64, 0.66), (0.035, 0.037, 0.042), (0.014, 0.015, 0.017), (0.05, 0.052, 0.058)


def _cabinet(w, d, h, rgb, plinth=0.08):
    return [bevelled('cab-body', (w, d, h - plinth), (0, 0, plinth + (h - plinth) / 2), rgb, 0.006, 2),
            bevelled('cab-plinth', (w - 0.03, d - 0.05, plinth), (0, 0, plinth / 2), DARK_STEEL, 0)]


def _louvres(w, h, z0, y, pitch=0.022, x=0.0):
    out = [bevelled('louvre-well', (w, 0.004, h), (x, y - 0.001, z0 + h / 2), GRILLE, 0)]
    for k in range(int(h / pitch)):
        out.append(sloped_bar('louvre', (w - 0.01, 0.014, 0.0025), (x, y - 0.004, z0 + (k + 0.5) * pitch), math.radians(32), (0.30, 0.31, 0.33)))
    return out


def _fan(x, y, z, r):
    """Axial fan behind a wire guard, axis along Y."""
    parts = []
    def disc(name, radius, depth, dy, rgb, verts=32):
        bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=(x, y + dy, z), rotation=(math.pi / 2, 0, 0))
        obj = bpy.context.object
        obj.name = name
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        parts.append(paint_vc(obj, rgb))
    disc('fan-well', r, 0.004, -0.001, GRILLE)
    disc('fan-hub', r * 0.3, 0.016, -0.008, FAN, 20)
    for k in range(7):
        a = k * 2 * math.pi / 7
        blade = cube_at('fan-blade', r * 0.62, 0.003, r * 0.34)
        blade.rotation_euler = (0.45, -a, 0)
        blade.location = (x + math.cos(a) * r * 0.62, y - 0.008, z + math.sin(a) * r * 0.62)
        bpy.context.view_layer.objects.active = blade
        bpy.ops.object.select_all(action='DESELECT')
        blade.select_set(True)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        parts.append(paint_vc(blade, FAN))
    for rr in (0.35, 0.6, 0.82, 1.0):
        bpy.ops.mesh.primitive_torus_add(major_radius=r * rr, minor_radius=0.0022, major_segments=36, minor_segments=5, location=(x, y - 0.02, z), rotation=(math.pi / 2, 0, 0))
        ring = bpy.context.object
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        parts.append(paint_vc(ring, (0.42, 0.43, 0.45)))
    return parts


def _panel(x, y, z, w=0.18, h=0.12):
    """Operator display with two status lamps."""
    return [bevelled('hmi-frame', (w, 0.014, h), (x, y - 0.006, z), DARK_STEEL, 0.004), bevelled('hmi-glass', (w * 0.82, 0.003, h * 0.62), (x, y - 0.0145, z + h * 0.08), (0.02, 0.16, 0.24), 0.001),
            bevelled('hmi-lamp', (0.008, 0.004, 0.008), (x - w * 0.3, y - 0.0145, z - h * 0.36), (0.04, 0.5, 0.12), 0), bevelled('hmi-lamp', (0.008, 0.004, 0.008), (x - w * 0.18, y - 0.0145, z - h * 0.36), (0.6, 0.35, 0.02), 0)]


def _room_export(parts, name):
    obj = join(parts, name)
    add_material(obj, name, WHITE)
    export_glb(obj, name + '.glb')


def build_room_assets():
    # perimeter cooler: warm air in at the top, cold air out under the raised floor
    clear_scene()
    w, d, h = 0.876, 0.879, 1.970  # Vertiv Liebert PDX
    parts = _cabinet(w, d, h, STEEL)
    for x in (-0.21, 0.21):
        parts += [bevelled('door-lock', (0.022, 0.014, 0.10), (x * 0.2, -d / 2 - 0.007, 1.0), DARK_STEEL, 0.003)]
        parts += [bevelled('return-grille', (0.38, d - 0.16, 0.006), (x, 0, h + 0.002), GRILLE, 0)]
        for k in range(17):
            parts.append(bevelled('return-bar', (0.38, 0.006, 0.014), (x, -d / 2 + 0.11 + k * 0.0425, h + 0.008), (0.34, 0.35, 0.37), 0))
    parts += [bevelled('door-seam', (0.004, 0.003, h - 0.16), (0, -d / 2 - 0.001, h / 2 + 0.03), GRILLE, 0)]
    parts += _panel(0.21, -d / 2, 1.52, 0.24, 0.16)
    _room_export(parts, 'room-cooler')

    # in-row cooler: half-width rack that blows into the cold aisle and draws from the hot aisle
    clear_scene()
    w, d, h = 0.3, 1.095, 1.991  # APC InRow RC
    parts = _cabinet(w, d, h, DARK_STEEL)
    for k in range(6):
        parts += _fan(0, -d / 2, 0.27 + k * 0.265, 0.115)
    parts += [bevelled('rear-well', (w - 0.05, 0.004, h - 0.26), (0, d / 2 + 0.001, h / 2 + 0.02), GRILLE, 0)]
    parts += _panel(0, -d / 2, 1.88, 0.16, 0.11)
    _room_export(parts, 'room-inrow')

    # lithium battery cabinet (Vertiv HPL P1): module drawers behind a perforated door, controls at eye height
    clear_scene()
    w, d, h = 0.6, 1.1, 2.0
    parts = _cabinet(w, d, h, DARK_STEEL)
    parts += _louvres(w - 0.1, 1.15, 0.16, -d / 2, 0.03) + _panel(0, -d / 2, 1.60, 0.30, 0.20) + [bevelled('door-lock', (0.022, 0.014, 0.10), (w / 2 - 0.035, -d / 2 - 0.007, 1.36), STEEL, 0.003)]
    _room_export(parts, 'room-cabinet')

    # battery stand: four shelves of monoblocs with their terminals and links
    clear_scene()
    w, d, h = 1.0, 0.7, 1.8
    parts = [bevelled('stand-post', (0.045, 0.045, h), (x, y, h / 2), DARK_STEEL, 0.002) for x in (-w / 2 + 0.0225, w / 2 - 0.0225) for y in (-d / 2 + 0.0225, d / 2 - 0.0225)]
    for k in range(4):
        z = 0.12 + k * 0.44
        parts.append(bevelled('stand-shelf', (w, d, 0.03), (0, 0, z), DARK_STEEL, 0.002))
        for c in range(8):  # Yuasa FXH100-12 blocks, 106 x 508 x 236 mm, terminals at the front
            x = (c - 3.5) * 0.112
            parts += [bevelled('battery', (0.106, 0.508, 0.222), (x, 0, z + 0.126), (0.02, 0.021, 0.024), 0.004), bevelled('battery-lid', (0.104, 0.506, 0.014), (x, 0, z + 0.244), (0.05, 0.052, 0.056), 0.002),
                      bevelled('battery-label', (0.07, 0.002, 0.07), (x, -0.255, z + 0.10), (0.55, 0.57, 0.6), 0),
                      bevelled('terminal', (0.018, 0.012, 0.018), (x - 0.03, -0.258, z + 0.205), (0.55, 0.03, 0.02), 0.002), bevelled('terminal', (0.018, 0.012, 0.018), (x + 0.03, -0.258, z + 0.205), (0.02, 0.02, 0.022), 0.002)]
        for c in range(7):
            parts.append(bevelled('battery-link', (0.05, 0.004, 0.012), ((c - 3) * 0.112, -0.266, z + 0.205), (0.45, 0.2, 0.06), 0.001))
    _room_export(parts, 'room-battery')

    # open diesel sets, size from the FG Wilson data sheets: alternator end with the control panel in front, radiator at the back
    for name, (l, w, h) in (('room-genset-33', (1.570, 0.760, 1.229)), ('room-genset-50', (1.680, 0.760, 1.336))):
        clear_scene()
        frame, engine, grey = (0.62, 0.36, 0.05), (0.10, 0.12, 0.13), (0.34, 0.35, 0.36)
        parts = [bevelled('set-tank', (w, l, 0.24), (0, 0, 0.17), frame, 0.008), bevelled('set-skid', (w - 0.06, l - 0.1, 0.05), (0, 0, 0.025), DARK_STEEL, 0)]
        rear = l / 2
        parts += [bevelled('radiator', (w - 0.08, 0.12, h - 0.42), (0, rear - 0.10, 0.31 + (h - 0.42) / 2), DARK_STEEL, 0.006)]
        parts += [bevelled('radiator-bar', (w - 0.14, 0.006, 0.008), (0, rear - 0.036, 0.36 + k * 0.034), grey, 0) for k in range(int((h - 0.52) / 0.034))]
        parts += [bevelled('shroud', (w - 0.2, 0.10, h - 0.56), (0, rear - 0.21, 0.36 + (h - 0.56) / 2), engine, 0.01)]
        ey = rear - 0.26 - l * 0.20
        parts += [bevelled('engine-block', (0.34, l * 0.38, 0.36), (0, ey, 0.55), engine, 0.012, 2), bevelled('engine-head', (0.26, l * 0.35, 0.14), (0, ey, 0.79), (0.15, 0.17, 0.18), 0.012, 2), bevelled('engine-sump', (0.28, l * 0.32, 0.12), (0, ey, 0.33), DARK_STEEL, 0.01)]
        parts += [bevelled('manifold', (0.07, l * 0.30, 0.07), (0.19, ey, 0.74), (0.24, 0.15, 0.10), 0.01), bevelled('air-filter', (0.16, 0.24, 0.16), (-0.20, ey - 0.05, 0.86), DARK_STEEL, 0.03, 3)]
        for dy in (-0.12, 0.0, 0.12):
            parts.append(bevelled('injector-line', (0.012, 0.012, 0.05), (0.02, ey + dy, 0.88), grey, 0))
        bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.21, depth=l * 0.26, location=(0, -l / 2 + 0.16 + l * 0.13, 0.53), rotation=(math.pi / 2, 0, 0))
        alt = bpy.context.object
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        parts.append(paint_vc(alt, grey))
        parts += [bevelled('terminal-box', (0.34, 0.26, 0.14), (0, -l / 2 + 0.32, 0.79), frame, 0.006), bevelled('panel-post', (0.05, 0.05, h - 0.62), (0, -l / 2 + 0.24, 0.42 + (h - 0.62) / 2), DARK_STEEL, 0),
                  bevelled('panel-case', (0.44, 0.17, 0.30), (0, -l / 2 + 0.13, h - 0.16), DARK_STEEL, 0.008)]
        parts += _panel(0, -l / 2 + 0.045, h - 0.15, 0.26, 0.17) + [bevelled('stop-button', (0.034, 0.02, 0.034), (0.17, -l / 2 + 0.036, h - 0.24), (0.55, 0.02, 0.02), 0.008, 3)]
        _room_export(parts, name)

    # automatic transfer switch in a steel wall enclosure (NetGeo NG-ATS100): the switch shows through the door window
    clear_scene()
    w, d, h = 0.5, 0.2, 0.7
    parts = [bevelled('panel-body', (w, d - 0.012, h), (0, 0.006, h / 2), STEEL, 0.004, 2), bevelled('panel-door', (w - 0.012, 0.012, h - 0.012), (0, -d / 2 + 0.006, h / 2), (0.68, 0.70, 0.72), 0.003, 2)]
    parts += [bevelled('window-frame', (0.35, 0.006, 0.19), (0, -d / 2 - 0.002, 0.29), DARK_STEEL, 0.003), bevelled('switch-face', (0.31, 0.003, 0.147), (0, -d / 2 - 0.0055, 0.29), (0.42, 0.44, 0.46), 0.001),
              bevelled('switch-band', (0.31, 0.002, 0.03), (0, -d / 2 - 0.0075, 0.345), (0.10, 0.11, 0.12), 0), bevelled('switch-lever', (0.05, 0.012, 0.018), (0.02, -d / 2 - 0.012, 0.285), (0.55, 0.04, 0.02), 0.003)]
    parts += [bevelled('source-mark', (0.016, 0.002, 0.016), (x, -d / 2 - 0.0075, 0.24), rgb, 0.002) for x, rgb in ((-0.10, (0.04, 0.45, 0.12)), (0.10, (0.6, 0.35, 0.02)))]
    parts += _panel(0, -d / 2, 0.53, 0.2, 0.12) + [bevelled('door-lock', (0.02, 0.012, 0.05), (w / 2 - 0.035, -d / 2 - 0.006, h / 2), DARK_STEEL, 0.003)]
    parts += [bevelled('hinge', (0.012, 0.016, 0.05), (-w / 2 + 0.002, -d / 2 + 0.006, z), DARK_STEEL, 0.002) for z in (0.12, h - 0.12)]
    parts += [bevelled('gland', (0.05, 0.05, 0.03), (x, 0.01, -0.013), DARK_STEEL, 0.008, 2) for x in (-0.14, 0.0, 0.14)]
    _room_export(parts, 'room-ats')

    # cable entry through the room wall: a flanged steel frame packed with sealing blocks, centred on the hole, depth along y
    clear_scene()
    parts = [bevelled('entry-block', (0.052, 0.20, 0.026), (x, 0, z), (0.05, 0.05, 0.055), 0.003) for x in (-0.108, -0.054, 0.054, 0.108) for z in (-0.028, 0.0, 0.028)]
    parts += [bevelled('entry-side', (0.012, 0.21, 0.108), (s * 0.142, 0, 0), STEEL, 0.001) for s in (-1, 1)] + [bevelled('entry-side', (0.296, 0.21, 0.012), (0, 0, s * 0.050), STEEL, 0.001) for s in (-1, 1)]
    for y in (-0.105, 0.105):
        parts += [bevelled('flange', (0.36, 0.004, 0.034), (0, y, s * 0.071), STEEL, 0.001) for s in (-1, 1)] + [bevelled('flange', (0.034, 0.004, 0.108), (s * 0.163, y, 0), STEEL, 0.001) for s in (-1, 1)]
        parts += [bevelled('flange-bolt', (0.012, 0.012, 0.012), (sx * 0.163, y * 1.04, sz * 0.071), DARK_STEEL, 0.002) for sx in (-1, 1) for sz in (-1, 1)]
    _room_export(parts, 'wall-entry')

    # drop-out plate: hooks over the tray's side rail, lies flat for half its reach and curves down, so cables never bend over an edge.
    # Origin on top of the rail, width along x, reach 0.18 away from the tray, 0.09 down
    clear_scene()
    line = [(-0.012, -0.03), (-0.012, 0.0), (0.0, 0.002), (0.09, 0.002)] + [(0.09 + 0.09 * math.sin(a), 0.002 - 0.09 * (1 - math.cos(a))) for a in (math.radians(k * 9) for k in range(1, 11))]
    half, thick = 0.08, 0.002
    verts = [(sx * half, y, z) for y, z in line for sx in (-1, 1)]
    faces = [(2 * k, 2 * k + 1, 2 * k + 3, 2 * k + 2) for k in range(len(line) - 1)]
    mesh = bpy.data.meshes.new('dropout')
    mesh.from_pydata(verts, [], faces)
    sheet = bpy.data.objects.new('dropout', mesh)
    bpy.context.collection.objects.link(sheet)
    bpy.context.view_layer.objects.active = sheet
    sheet.select_set(True)
    solid = sheet.modifiers.new('sheet', 'SOLIDIFY')
    solid.thickness = thick
    bpy.ops.object.modifier_apply(modifier='sheet')
    parts = [paint_vc(sheet, (0.30, 0.31, 0.32))]
    for sx in (-1, 1):  # raised lips keep the bundle on the plate
        for (y0, z0), (y1, z1) in zip(line[2:], line[3:]):
            run = math.hypot(y1 - y0, z1 - z0)
            parts.append(sloped_bar('lip', (0.003, run + 0.002, 0.012), (sx * half, (y0 + y1) / 2, (z0 + z1) / 2 + 0.005), math.degrees(math.atan2(z1 - z0, y1 - y0)), (0.30, 0.31, 0.32)))
    _room_export(parts, 'tray-dropout')

    # the pipe outside that takes the cables down to the ground: open top at 1.0, one unit tall and scaled to its length
    clear_scene()
    bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.055, depth=1.0, end_fill_type='NOTHING', location=(0, 0, 0.5))
    pipe = bpy.context.object
    solid = pipe.modifiers.new('wall', 'SOLIDIFY')
    solid.thickness = 0.005
    bpy.ops.object.modifier_apply(modifier='wall')
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    _room_export([paint_vc(pipe, (0.30, 0.31, 0.32))], 'wall-conduit')


# ─── Tower structures (Slice 7, tower-structure-taxonomy.md memory) ────────
# NORMALIZED unit height (1.0) for every structure below — the taxonomy
# research deliberately found NO authoritative (standard/regulator) height
# range for any tower type, only vendor-blog numbers that are explicitly
# excluded as a fact source. So these meshes carry no real-world dimension
# claim; they are representative/derived silhouettes only, meant to be
# rescaled by Site.tower.height_agl_m at render time. Only 3 structure_type
# values exist (monopole/self-supporting-lattice/guyed-mast); guyed-mast
# reuses one of these two pole/lattice meshes (its guy cables are a separate
# line-render system, deliberately NOT modelled this slice). rooftop/
# ground-mount/camouflage are placement/material attributes, not distinct
# meshes (taxonomy §5) — no mesh is built for them.

def build_monopole():
    """Monopole tower (Perda Probolinggo §8(2)(c): round "tiang bundar" sub-shape). ponytail:
    the simplest shape that still reads as a monopole is a single tapered cylinder, so it's
    exactly that (reuses the frustum() helper already used for the RJ45/LC boots above)."""
    clear_scene()
    obj = frustum('tower-monopole', r_top=0.012, r_bottom=0.035, sz=1.0, cz=1.0, sides=12)
    add_material(obj, 'tower-monopole-steel', (0.5, 0.5, 0.52))
    export_glb(obj, 'tower-monopole.glb')


def build_lattice_tower(legs, name, filename):
    """Self-supporting lattice tower, generic (Perda Probolinggo §8(2)(a): kaki-4/kaki-3).
    Stepped taper: N modules stacked, each module's footprint constant within itself and
    narrower than the module below it (classic lattice "wedding-cake" silhouette) — legs are
    straight verticals per module rather than continuously slanted, kept as the simplest
    topology that still reads as a tapering lattice tower."""
    clear_scene()
    n_modules = 6
    r_base, r_top = 0.06, 0.015
    leg_w = 0.006
    dz = 1.0 / n_modules
    angles = [2 * math.pi * i / legs for i in range(legs)]
    parts = []
    for m in range(n_modules):
        r = r_base + (r_top - r_base) * (m / (n_modules - 1))
        z0, z1 = m * dz, (m + 1) * dz
        corners = [(r * math.cos(a), r * math.sin(a)) for a in angles]
        for i, (cx, cy) in enumerate(corners):
            nx, ny = corners[(i + 1) % legs]
            parts.append(strut(f'leg-{m}-{i}', (cx, cy, z0), (cx, cy, z1), leg_w))
            parts.append(strut(f'ring-{m}-{i}', (cx, cy, z1), (nx, ny, z1), leg_w))
            parts.append(strut(f'brace-{m}-{i}', (cx, cy, z0), (nx, ny, z1), leg_w))
    obj = join(parts, name)
    add_material(obj, f'{name}-steel', (0.5, 0.5, 0.52))
    export_glb(obj, filename)


def build_lattice4():
    build_lattice_tower(4, 'tower-lattice4', 'tower-lattice4.glb')


def build_lattice3():
    # Optional per briefing ("buat hanya kalau murah") — build_lattice_tower() already
    # parametrises leg count, so this costs one extra call, not new geometry code.
    build_lattice_tower(3, 'tower-lattice3', 'tower-lattice3.glb')


def build_fidelity_assets(only=()):
    """High-fidelity pilots (Cisco C9300-48P, MikroTik CCR2116, Ruckus ICX 7850-32Q).

    Textures in tools/blender/textures are git-ignored; generate them locally first with fidelity_textures.py. Each key runs isolated and the
    scene is reset after it, so one process can build up to 4 keys; returns the keys that failed."""
    failed = []
    for key, (build, rel) in fidelity_devices.BUILDERS.items():
        if not only or key in only:
            if not fidelity_devices.fx.isolated(key, build, os.path.join(OUT_DIR, rel)):
                failed.append(key)
    unknown = [k for k in only if k not in fidelity_devices.BUILDERS and k not in fidelity_devices.MODULE_BUILDERS]
    if unknown:
        print('FAILED unknown keys', *unknown, flush=True)
    return failed + fidelity_devices.build_module_assets(os.path.join(OUT_DIR, 'modules'), only) + unknown


def build_legacy_assets():
    """Every build_assets.py model (connectors, cages, legacy chassis, passive, structures); fidelity GLBs excluded."""
    build_rj45()
    build_lc()
    build_sfp_lc()
    build_sfp_dac()
    build_qsfp_dac()
    build_qsfp_optical('lc')
    build_qsfp_optical('mpo')
    build_sfp_rj45()
    build_rj45_hood()
    build_jack_rj45()
    build_jack_lc()
    build_room_assets()
    build_battery_plug()
    build_pylontech_us2000c()
    build_huawei_dcdu_12b()
    build_outlet_iec('c13')
    build_outlet_iec('c19')
    build_outlet_cee7()
    build_plug_cee7()
    build_outlet_bs1363()
    build_plug_bs1363()
    build_outlet_nema5()
    build_plug_nema5()
    build_outlet_as3112()
    build_plug_as3112()
    build_iec_plug('c13')
    build_iec_plug('c19')
    build_qsfp_pull_loop()
    build_sfp_cage()
    build_qsfp_cage()
    build_chassis_mikrotik_ccr2004()
    build_chassis_mikrotik_crs317()
    build_chassis_mikrotik_crs328()
    build_rb5009_k79()
    if '--preview-rb5009' in sys.argv:
        render_rb5009_preview()
    build_huawei_ma5800_x2()
    build_huawei_s5735_l48t4s_a_v2()
    build_tplink_sg3428x()
    build_alliedtelesis_x230_28gp()
    build_fs_s5860_48sc()
    build_mikrotik_hex_rb750gr3()
    build_forcepoint_n60l()
    build_sku_refresh_assets()
    build_sku_refresh4_assets()
    build_pack_batch5_assets()
    build_pack_batch6_assets()
    build_pack_batch7_assets()
    build_sku_refresh2_assets()
    build_sku_refresh3_assets()
    build_ruijie_rg_nbr6215_e()
    build_baicells_neutrino430()
    build_passive_assets()
    build_rj11_cage()
    build_cabinet_outdoor()
    build_monopole()
    build_lattice4()
    build_lattice3()


if __name__ == '__main__':
    if '--list-fidelity' in sys.argv:  # keys for tools/blender/run_blender.py
        print('FIDELITY_KEYS', *fidelity_devices.BUILDERS, *fidelity_devices.MODULE_BUILDERS)
        raise SystemExit(0)
    if '--only-fidelity' in sys.argv:
        failed = build_fidelity_assets(sys.argv[sys.argv.index('--only-fidelity') + 1:])
        print('done', 'FAILED: ' + ' '.join(failed) if failed else '')
        raise SystemExit(1 if failed else 0)
    if '--only-legacy' in sys.argv:  # per-device rebuild by GLB file stem (run_blender.py build <stem>)
        EXPORT_ONLY = set(sys.argv[sys.argv.index('--only-legacy') + 1:])
        # A stem a fidelity builder also writes is superseded by it (the full build runs fidelity last): never let a
        # legacy rebuild overwrite that GLB with the older model.
        owned = {os.path.splitext(os.path.basename(rel))[0] for _, rel in fidelity_devices.BUILDERS.values()}
        for stem in sorted(EXPORT_ONLY & owned):
            print(f'FAILED {stem}: owned by a fidelity builder, rebuild it by its fidelity key instead', flush=True)
        if EXPORT_ONLY & owned:
            raise SystemExit(1)
        # A stem whose GLB path is a literal inside a top-level zero-argument builder runs only that builder (the full
        # legacy pass takes minutes under the desktop CPU cap); anything else falls back to the full pass.
        import inspect
        import re
        fast, current = {}, None
        with open(__file__, encoding='utf-8') as handle:
            source = handle.read().splitlines()
        for line in source:
            if line.startswith('def '):
                name = line[4:line.index('(')]
                fn = globals().get(name)
                current = fn if fn and not inspect.signature(fn).parameters else None
            for rel in re.findall(r"'brands/[^']+\.glb'", line):
                if current:
                    fast.setdefault(os.path.splitext(os.path.basename(rel.strip("'")))[0], current)
        # f-string paths are invisible to the scan above: map those stems to their builder by hand
        fast.update({stem: build_passive_assets for stem in ('panduit-dp246x88tgy', 'panduit-dp48688tgy')})
        fast.update({'boot-rj45': build_rj45, 'connector-rj45-hood': build_rj45_hood, 'boot-lc': build_lc, 'connector-sfp-lc': build_sfp_lc,
                     'connector-sfp-dac': build_sfp_dac, 'connector-qsfp-dac': build_qsfp_dac, 'connector-sfp-rj45': build_sfp_rj45,
                     'connector-qsfp-lc': lambda: build_qsfp_optical('lc'), 'connector-qsfp-mpo': lambda: build_qsfp_optical('mpo'),
                     'connector-iec-c13': lambda: build_iec_plug('c13'), 'connector-iec-c19': lambda: build_iec_plug('c19'),
                     'connector-qsfp-pull-loop': build_qsfp_pull_loop, 'jack-rj45': build_jack_rj45, 'jack-lc': build_jack_lc, 'plug-battery': build_battery_plug, 'adapter-wall': build_adapter_wall, 'plug-dc-barrel': build_plug_dc_barrel, 'ferrule': build_ferrule, 'mcb-bridge': build_mcb_bridge, 'mcb-lever': build_mcb_lever, 'lug-ring': build_lug_ring, 'lug-ring-small': build_lug_ring_small, 'lug-fork': build_lug_fork, 'lug-ring-90': build_lug_ring_90, 'lug-two-hole-90': build_lug_two_hole_90, 'plug-epc': build_plug_epc, 'plug-dc-inline': build_plug_dc_inline,
                     'outlet-iec-c13': lambda: build_outlet_iec('c13'), 'outlet-iec-c19': lambda: build_outlet_iec('c19'),
                     **{f'{part}-{std}': globals()[f'build_{part}_{std}'] for part in ('outlet', 'plug') for std in ('cee7', 'bs1363', 'nema5', 'as3112')}})
        fast.update({'corning-cch-01u': build_corning_cch_01u, 'hubersuhner-lisa-1u-right': build_hubersuhner_lisa_1u,
                     'rittal-pdu-7955-255': build_rittal_pdu_7955_255})
        if EXPORT_ONLY <= set(fast):
            for builder in dict.fromkeys(fast[stem] for stem in sorted(EXPORT_ONLY)):
                builder()
        else:
            build_legacy_assets()
        missing = sorted(EXPORT_ONLY - EXPORTED)
        print('done', 'FAILED unknown legacy stems: ' + ' '.join(missing) if missing else '')
        raise SystemExit(1 if missing else 0)
    if '--list-legacy' in sys.argv:
        EXPORT_ONLY = set()  # build everything, write nothing: collects every legacy stem
        build_legacy_assets()
        print('LEGACY_STEMS', *sorted(EXPORTED_ALL))
        raise SystemExit(0)
    if '--only-passive' in sys.argv:
        build_passive_assets()
        print('done')
        raise SystemExit(0)
    if '--only-sku-refresh' in sys.argv:
        build_sku_refresh_assets()
        print('done')
        raise SystemExit(0)
    if '--only-sku-refresh2' in sys.argv:
        build_sku_refresh2_assets()
        print('done')
        raise SystemExit(0)
    if '--only-sku-refresh3' in sys.argv:
        build_sku_refresh3_assets()
        print('done')
        raise SystemExit(0)
    if '--only-sku-refresh4' in sys.argv:
        build_sku_refresh4_assets()
        print('done')
        raise SystemExit(0)
    if '--only-pack-batch5' in sys.argv:
        build_pack_batch5_assets()
        print('done')
        raise SystemExit(0)
    if '--only-pack-batch6' in sys.argv:
        build_pack_batch6_assets()
        print('done')
        raise SystemExit(0)
    if '--only-pack-batch7' in sys.argv:
        build_pack_batch7_assets()
        print('done')
        raise SystemExit(0)
    build_legacy_assets()
    build_fidelity_assets()
    print('done')
