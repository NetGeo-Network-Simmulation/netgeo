"""MikroTik K-79 rackmount kit for RB5009/L009 routers, built as real bent sheet metal.

Sources (vendor domain only, hashes in the memory note):
  https://mikrotik.com/product/rb5009_mount   product page, official gallery 2070/2071 (3/4 views)
  https://cdn.mikrotik.com/web-assets/product_files/K79_230513.pdf   assembly sheet: 2 brackets L/R, 16 screws,
      1-, 2- and 4-unit mounting, break-away tear line between ear plate and inner strip.
V (verified): 1U = 44.45 mm, 19" rack face 482.6 mm, EIA-310 hole pitch 15.875/12.7/15.875 mm,
  RB5009 body 220 x 125 x 22 mm (so each side bracket spans (482.6 - 220) / 2 = 131.3 mm).
authored (MikroTik publishes no kit drawing): sheet 1.5 mm, inner bend radius 1.5 mm, flange depth 38 mm,
  slot / knock-out / tear-line / strip-hole sizes, flange window, screw positions. Proportions follow the
  official photos and the assembly sheet.
Layout per side (s = -1 left, +1 right), device centred on the origin, front plane y = -62.5 mm:
  ear plate (rack slots at the outer edge, debossed knock-out) -> tear line -> inner strip (hole column, two
  slots) -> 90 deg bend -> flange that runs back along the device side wall (window, two screw holes).
"""
import math
import os

import bmesh
import bpy
import fidelity as fx
from mathutils import Matrix, Vector

T, RI = 1.5, 1.5                 # sheet thickness, inner bend radius (authored)
U = 44.45                        # 1U (V)
EDGE = 482.6 / 2                 # rack face half width (V)
DEV_HALF = 110.0                 # RB5009 half width (V)
FRONT = -62.5                    # RB5009 front plane (V, 125 mm deep body centred)
FLANGE_D = 38.0                  # flange depth behind the front plane (authored)
HOLE_Z = 15.875                  # EIA-310 outer hole offset from the 1U centre (V)
SLOT_X = EDGE - 8.75             # EIA-310 hole centre sits 8.75 mm in from the rack edge (V)
BEND_C = (DEV_HALF + T + RI, FRONT + T + RI)  # bend arc centre (x, y) for s = +1


def _stadium(cx, cz, w, h, n=8):
    """Obround outline, long axis along the larger side."""
    r = min(w, h) / 2
    half = (max(w, h) - 2 * r) / 2
    horiz = w >= h
    ends = ((-half, 0), (half, 0)) if horiz else ((0, -half), (0, half))
    pts = []
    for (ox, oz), a0 in ((ends[1], -90 if horiz else 0), (ends[0], 90 if horiz else 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 180 * i / n)
            pts.append((cx + ox + r * math.cos(a), cz + oz + r * math.sin(a)))
    return pts


def _round_rect(cx, cz, w, h, r, n=5):
    pts = []
    for (sx, sz, a0) in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + sx * (w / 2 - r) + r * math.cos(a), cz + sz * (h / 2 - r) + r * math.sin(a)))
    return pts


def _outward(bm):
    """Make face winding point out of the solid; EXACT booleans treat an inside-out solid as empty."""
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bm.calc_volume(signed=True) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)


def _prism(bm, poly, axis, a0, a1):
    """Extrude a convex 2D outline along `axis` ('y': outline is (x, z); 'x': outline is (y, z))."""
    def at(p, a):
        return (p[0], a, p[1]) if axis == 'y' else (a, p[0], p[1])
    lo = [bm.verts.new(at(p, a0)) for p in poly]
    hi = [bm.verts.new(at(p, a1)) for p in poly]
    bm.faces.new(lo)
    bm.faces.new(hi[::-1])
    for i in range(len(poly)):
        j = (i + 1) % len(poly)
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))


def _cutter(prisms):
    bm = bmesh.new()
    for poly, axis, a0, a1 in prisms:
        _prism(bm, poly, axis, a0, a1)
    _outward(bm)
    mesh = bpy.data.meshes.new('cutter')
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new('cutter', mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _punch(target, prisms):
    cutter = _cutter(prisms)
    bpy.context.view_layer.objects.active = target
    mod = target.modifiers.new('punch', 'BOOLEAN')
    mod.operation, mod.solver, mod.object = 'DIFFERENCE', 'EXACT', cutter
    mod.use_self = mod.use_hole_tolerant = True
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)


def _profile():
    """Top-view section of one bracket (s = +1): ear plate, bend arc, flange."""
    cx, cy = BEND_C
    ro, ri = RI + T, RI
    pts = [(EDGE, FRONT), (cx, FRONT)]
    pts += [(cx + ro * math.cos(math.radians(a)), cy + ro * math.sin(math.radians(a))) for a in range(-80, -180, -10)]
    pts += [(DEV_HALF, cy), (DEV_HALF, FRONT + FLANGE_D), (DEV_HALF + T, FRONT + FLANGE_D), (DEV_HALF + T, cy)]
    pts += [(cx + ri * math.cos(math.radians(a)), cy + ri * math.sin(math.radians(a))) for a in range(-180, -80, 10)]
    pts += [(EDGE, FRONT + T)]
    return pts


def _bracket(side, mat):
    s = 1 if side == 'right' else -1
    bm = bmesh.new()
    face = bm.faces.new([bm.verts.new((x, y, -U / 2)) for x, y in _profile()])
    ext = bmesh.ops.extrude_face_region(bm, geom=[face])
    top = [v for v in ext['geom'] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, U), verts=top)
    # Rounded outer corners of the ear plate (rack edge x = EDGE, top/bottom z).
    corners = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-6
               and all(abs(v.co.x - EDGE) < 1e-6 and abs(abs(v.co.z) - U / 2) < 1e-6 for v in e.verts)]
    bmesh.ops.bevel(bm, geom=corners, offset=3.0, segments=5, affect='EDGES')
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    if s < 0:
        bmesh.ops.scale(bm, vec=(-1, 1, 1), verts=bm.verts)
    _outward(bm)
    assert bm.calc_volume(signed=True) > 0
    mesh = bpy.data.meshes.new(f'k79-{side}-ear')
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f'k79-{side}-ear', mesh)
    bpy.context.scene.collection.objects.link(obj)
    mesh.materials.append(mat)

    py0, py1 = FRONT - 1.0, FRONT + T + 1.0                      # y span that cuts the ear plate only
    X = lambda x: s * x                                          # noqa: E731
    # 1) debossed knock-out (0.6 mm deep) between the rack slots and the tear line.
    pocket = [(X(x), z) for x, z in _stadium(175.0, 0, 56.0, 27.0)]
    _punch(obj, [(pocket, 'y', FRONT - 1.0, FRONT + 0.6)])
    # 2) through holes: EIA slots, knock-out screw pattern, tear-line slits, strip holes.
    cuts = [(_stadium(X(SLOT_X), z, 9.5, 6.9), 'y', py0, py1) for z in (-HOLE_Z, HOLE_Z)]
    cuts += [(_stadium(X(x), z, 4.2, 4.2, 6), 'y', py0, py1) for x in (176.0, 190.0) for z in (-6.5, 6.5)]
    cuts.append((_stadium(X(157.0), 0, 4.2, 12.0), 'y', py0, py1))
    cuts += [(_stadium(X(134.0), -18.4 + i * 4.6, 1.0, 3.2, 3), 'y', py0, py1) for i in range(9)]
    cuts += [(_stadium(X(127.0), -15.0 + i * 5.0, 3.2, 3.2, 6), 'y', py0, py1) for i in range(7)]
    cuts += [(_stadium(X(119.0), z, 6.5, 4.5), 'y', py0, py1) for z in (-HOLE_Z, HOLE_Z)]
    # 3) flange: window and the two screw holes (device side).
    fx0, fx1 = sorted((s * (DEV_HALF - 1.0), s * (DEV_HALF + T + 1.0)))
    window = _round_rect(FRONT + 20.5, 0, 23.0, 22.0, 4.0)
    cuts += [(window, 'x', fx0, fx1)]
    cuts += [(_stadium(-45.0, z, 3.4, 3.4, 6), 'x', fx0, fx1) for z in (-16.6, 16.6)]
    _punch(obj, cuts)
    # Slight edge break on every sharp edge, like a deburred stamping.
    bevel = obj.modifiers.new('edge-break', 'BEVEL')
    bevel.width, bevel.segments, bevel.limit_method, bevel.angle_limit = 0.2, 1, 'ANGLE', math.radians(35)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    return obj, s


def _screws(side_signs, mat):
    bm = bmesh.new()
    for s in side_signs:
        for z in (-16.6, 16.6):
            m = Matrix.Translation(Vector((s * (DEV_HALF + T + 0.8), -45.0, z))) @ Matrix.Rotation(math.radians(90 * s), 4, 'Y')
            bmesh.ops.create_cone(bm, cap_ends=True, segments=14, radius1=2.85, radius2=2.35, depth=1.6, matrix=m)
    mesh = bpy.data.meshes.new('k79-screws')
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new('k79-screws', mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _material(name, rgb, rough, metal):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    lin = (*(fx._srgb_to_linear(c) for c in rgb), 1)
    mat.diffuse_color = lin
    bsdf = mat.node_tree.nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = lin
    bsdf.inputs['Roughness'].default_value, bsdf.inputs['Metallic'].default_value = rough, metal
    return mat


def build_k79(out):
    """Two bent-steel brackets + screws; anchors `mount_device`, `ear_l`, `ear_r` (mm values scaled to metres)."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    steel = _material('k79-powder-coat', (0.095, 0.10, 0.108), 0.52, 0.30)   # satin black powder coat (photos)
    screw = _material('k79-screw-black-oxide', (0.12, 0.125, 0.13), 0.38, 0.85)
    objs = []
    for side in ('left', 'right'):
        obj, _ = _bracket(side, steel)
        objs.append(obj)
    objs.append(_screws((-1, 1), screw))
    for obj in objs:
        obj.data.transform(Matrix.Scale(0.001, 4))
    ear_x = (EDGE + DEV_HALF) / 2
    for name, loc, extras in (
        ('mount_device', (0, 0, 0), {'w_mm': 220.0, 'h_mm': 22.0, 'd_mm': 125.0}),
        ('ear_l', (-ear_x, FRONT, 0), {'slot_z_mm': HOLE_Z}),
        ('ear_r', (ear_x, FRONT, 0), {'slot_z_mm': HOLE_Z}),
    ):
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector(loc) * 0.001
        for key, value in extras.items():
            anchor[key] = value
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)
