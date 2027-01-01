"""Parametric 19-inch enclosure builder: one builder, one RACKS table, one GLB per vendor SKU.

Only SKUs whose vendor documents were read (see SOURCES in the table below and the RACK-1 research ledger
`research/rack-real-models-2026-10-31.md`) are listed. A rack without a primary source stays on the procedural
fallback in `frontend/src/lib/three/rack3d.ts` instead of getting a guessed model.

Coordinates are millimetres in Blender's frame: +X right, -Y front, +Z up; the origin is the footprint centre
at the bottom of the frame (casters / feet hang below z = 0). glTF export (Y-up) maps that onto the runtime
rack group (+Z front, +Y up, same origin), so the EIA rail planes below are byte-for-byte the planes
`rack3d.ts` mounts devices on: front flange centre y = -(d/2 - 93.2), rear y = d/2 - 160, first hole z = 55.

Named nodes the frontend reads (empties unless stated): `door_front`, `door_rear_l`, `door_rear_r` (hinge pivots,
rotate about Y; the door meshes are children), `rail_fl/fr/rl/rr` (extras: ru_count, ru_pitch_mm, ru_centers_mm,
hole_pitch_mm), `pdu_mount_l/r`, `roof_entry_<n>` (extras: w_mm, d_mm). Mesh objects are `<group>__<material>`.
Budget: <= 4 materials (main, dark, rail, door), <= ~15k triangles, no external textures (rail and perforation
alpha textures are generated here and packed into the GLB).
"""
import math
import os
import sys
import tempfile

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fidelity as fx

RU = 44.45                 # EIA-310 1U
HOLE_X = 232.55            # EIA-310 hole-centre spacing 465.1 mm
HOLE_SQ = 9.5              # square hole, EIA-310
HOLE_OFFS = (6.35, 22.225, 38.1)   # 15.875 / 15.875 mm inside a U, 12.7 mm across the U boundary
RAIL_Z0 = 55.0             # same as rack3d.ts
FRONT_RAIL_OFF, REAR_RAIL_OFF = 93.2, 160.0   # from the envelope; same as RAIL_FACE in railFit.ts
DOOR_T, HANDLE = 14.0, 14.0
PX_U = 192                 # rail texture pixels per U
RAIL_W_PX = 110            # 25.5 mm flange
GLYPH_SX, GLYPH_SY = 4, 6  # rail number pixel size: 0.93 x 1.39 mm per font cell, glyph 2.8 x 6.9 mm
FLANGE_W = RAIL_W_PX * RU / PX_U
PERF_PITCH = 8.0           # authored hole pitch of the door texture, mm

RACKS = {
    'apc': dict(
        out='racks/apc-netshelter-sx-ar3100.glb', u=42, w=600.0, d=1070.0, h=1991.0,
        # V: apc.com/se.com AR3100 page + 990-2183J user guide (sha256 in the ledger): 1991x600x1070, black, 69% perforated
        # door, removable/reversible front door, split rear doors, lockable side panels, casters + leveling feet, roof/side/bottom
        # cable openings, two rear 0U accessory channels.
        main=(26, 26, 28), dark=(58, 60, 64), main_rough=.55, main_metal=.35,
        perf=.69, perf_shape='hex', sides=True, casters=True, channels=True, rod=False,
        roof='apc',
    ),
    'rittal': dict(
        out='racks/rittal-ts-it-5508-110.glb', u=42, w=597.0, d=1024.0, h=1998.5,
        # V: rittal.com variantdetail 5508110 + "Tecnica en detalle" TS IT sheet: 597x1998.5x1024 outer, RAL 7035 frame/doors,
        # RAL 9005 interior, 85% honeycomb front door (aluminium), split vented rear door, no side panels, open base frame,
        # multi-piece roof with brush strips across the full depth, four-point locking rod.
        main=(203, 208, 204), dark=(16, 16, 18), main_rough=.5, main_metal=.3,
        perf=.85, perf_shape='hex', sides=False, casters=False, channels=False, rod=True,
        roof='strips',
    ),
    'apc-wide': dict(
        out='racks/apc-netshelter-sx-ar3150.glb', u=42, w=750.0, d=1070.0, h=1991.0, lane=600.0,
        # V: AR3150 data sheet (mouser.com copy): 1991.4 x 750 x 1070 mm, black, casters, feet, sides; doors and roof as AR3100.
        main=(26, 26, 28), dark=(58, 60, 64), main_rough=.55, main_metal=.35,
        perf=.69, perf_shape='hex', sides=True, casters=True, channels=True, rod=False, roof='apc',
    ),
    'vertiv': dict(
        out='racks/vertiv-vr3100.glb', u=42, w=600.0, d=1100.0, h=2000.0,
        # V: VR rack selection guide SL-11367: 600 x 1100 x 2000 mm, RAL 7021, single front and split rear doors 77 % perforated, casters + feet, split sides.
        main=(40, 42, 45), dark=(24, 25, 27), main_rough=.6, main_metal=.3,
        perf=.77, perf_shape='hex', sides='split', casters=True, channels=True, rod=False, roof='apc',
    ),
    'vertiv-wide': dict(
        out='racks/vertiv-vr3350.glb', u=42, w=800.0, d=1200.0, h=2000.0, lane=600.0,
        # V: VR3350 submittal drawing: 42U x 800 x 1200 mm, two lift-off panels a side; the rest as VR3100.
        main=(40, 42, 45), dark=(24, 25, 27), main_rough=.6, main_metal=.3,
        perf=.77, perf_shape='hex', sides='split', casters=True, channels=True, rod=False, roof='apc',
    ),
    'cpi': dict(
        out='racks/cpi-zetaframe-za12-a1000-71.glb', u=42, w=600.0, d=1000.0, h=2017.0,
        # V: chatsworth.com ZA12-A1000-71 and the service parts cut sheet: 2017 x 600 x 1000 mm, black, no sides, single front and double rear door,
        # 78 % perforated, casters + feet, top panel with sealed openings (their place is authored).
        main=(28, 28, 30), dark=(54, 55, 58), main_rough=.55, main_metal=.35,
        perf=.78, perf_shape='hex', sides=False, casters=True, channels=True, rod=False, roof='apc',
    ),
    'eaton': dict(
        out='racks/eaton-re-42u-600-1000.glb', u=42, w=600.0, d=1000.0, h=2000.0,
        # V: RE Series sheet: split sides with latches, doors front and rear. Share of the perforation UNVERIFIED (0.77 is the RS Series).
        main=(30, 30, 32), dark=(56, 57, 60), main_rough=.55, main_metal=.35,
        perf=.77, perf_shape='hex', sides='split', casters=True, channels=True, rod=False, roof='apc',
    ),
    'hpe': dict(
        out='racks/hpe-g2-enterprise-p9k37a.glb', u=42, w=600.0, d=1075.0, h=2015.0,
        # V: QuickSpecs a00002907enw: 42U 600 x 1075 mm (P9K37A). Perforation, sides and openings UNVERIFIED, drawn after the other cabinets.
        main=(44, 45, 48), dark=(26, 27, 29), main_rough=.55, main_metal=.35,
        perf=.70, perf_shape='hex', sides=True, casters=True, channels=True, rod=False, roof='apc',
    ),
    'dell': dict(
        out='racks/dell-4210.glb', u=42, w=600.0, d=1200.0, h=2010.0,
        # Envelope as in RACK_SPECS; perforation, sides and openings UNVERIFIED.
        main=(30, 31, 33), dark=(56, 57, 60), main_rough=.55, main_metal=.35,
        perf=.70, perf_shape='hex', sides=True, casters=True, channels=True, rod=False, roof='apc',
    ),
    'apc-open4': dict(
        out='racks/apc-open-frame-ar203a.glb', u=44, w=600.0, d=1000.0, h=2130.0, open=True, lane=711.0,
        # V: AR203A page and data sheet: 44U, 2130 x 600 x 747 mm, black, square holes, 907 kg. Picture: four posts with a broad face that carries the
        # holes near its inner edge, cross bars front and back at top and bottom, lighter bars along the sides. `d` is the floor the app keeps for it:
        # the 747 mm frame, 93 mm for cables in front and 160 mm for the power strips behind. The side plates for cables are authored.
        main=(24, 24, 26), dark=(54, 55, 58), main_rough=.5, main_metal=.4,
    ),
}
RAIL_ROWS = 52             # the rail texture numbers this many units; a rack shows the lower part of it


# --------------------------------------------------------------------------- textures / materials
_FONT = {'0': '111101101101111', '1': '010110010010111', '2': '111001111100111', '3': '111001111001111',
         '4': '101101111001001', '5': '111100111001111', '6': '111100111101111', '7': '111001001001001',
         '8': '111101111101111', '9': '111101111001111'}


def _image(name, w, h, pixels):
    """Generated pixels -> temp PNG -> file-backed packed image (the glTF exporter re-renders GENERATED images as black)."""
    gen = bpy.data.images.new(name + '-gen', w, h, alpha=True)
    gen.pixels.foreach_set(pixels)
    path = os.path.join(tempfile.mkdtemp(prefix='rackimg-'), name + '.png')
    gen.filepath_raw, gen.file_format = path, 'PNG'
    gen.save()
    bpy.data.images.remove(gen)
    img = bpy.data.images.load(path)
    img.colorspace_settings.name = 'sRGB'
    img.pack()
    img.filepath = ''
    os.remove(path)
    os.rmdir(os.path.dirname(path))
    return img


def rail_image(u=RAIL_ROWS, zinc=(.69, .71, .72, 1.0), ink=(.06, .06, .07, 1.0)):
    """Zinc flange, square EIA holes (alpha 0), a 7 mm tall number beside the middle hole of every U (1 = bottom)."""
    s = PX_U / RU
    w, h = RAIL_W_PX, PX_U * u
    hole_rows = set()
    for o in HOLE_OFFS:
        c = o * s
        hole_rows.update(range(int(round(c - HOLE_SQ * s / 2)), int(round(c + HOLE_SQ * s / 2))))
    x0, x1 = int(round(w / 2 - HOLE_SQ * s / 2)), int(round(w / 2 + HOLE_SQ * s / 2))
    solid = list(zinc) * w
    holed = list(zinc) * x0 + [0, 0, 0, 0] * (x1 - x0) + list(zinc) * (w - x1)
    mid = int(round(HOLE_OFFS[1] * s))
    gh = 5 * GLYPH_SY
    cell = 3 * GLYPH_SX + 2
    pix = []
    for k in range(1, u + 1):
        text = str(k)
        for r in range(PX_U):
            row = list(holed if r in hole_rows else solid)
            gy = r - (mid - gh // 2)    # glyph row from the bottom
            if 0 <= gy < gh and len(text) * cell - 2 <= x0 - 3:
                for i, ch in enumerate(text):
                    bits = _FONT[ch][(4 - gy // GLYPH_SY) * 3:(4 - gy // GLYPH_SY) * 3 + 3]
                    for bx, bit in enumerate(bits):
                        if bit == '1':
                            for dx in range(GLYPH_SX):
                                px = 3 + i * cell + bx * GLYPH_SX + dx
                                row[px * 4:px * 4 + 4] = ink
            pix += row
    return _image('rail-holes', w, h, pix)


def perf_image(open_fraction, rgb):
    """Hex lattice tile (2 cells): holes alpha 0. Hexagon across-flats a gives open fraction (a/p)^2."""
    tw, th = 64, 111                      # p = 64 px, p*sqrt(3) = 110.85 px
    a = math.sqrt(open_fraction) * tw
    r, g, b = (c / 255 for c in rgb)
    pix = []
    for y in range(th):
        for x in range(tw):
            hole = False
            for cx, cy in ((0, 0), (tw / 2, th / 2), (tw, 0), (0, th), (tw, th)):
                dx, dy = x + .5 - cx, y + .5 - cy
                # flats facing the neighbours at 0, 60 and 120 degrees
                if all(abs(dx * math.cos(t) + dy * math.sin(t)) <= a / 2 for t in (0, math.pi / 3, 2 * math.pi / 3)):
                    hole = True
                    break
            pix += [r, g, b, 0.0 if hole else 1.0]
    return _image('perforation', tw, th, pix)


def _material(name, rgb, rough, metal, image=None, double=False, cutoff=0.5):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes['Principled BSDF']
    lin = [fx._srgb_to_linear(c) for c in rgb]
    mat.diffuse_color = (*lin, 1)
    bsdf.inputs['Base Color'].default_value = (*lin, 1)
    bsdf.inputs['Roughness'].default_value, bsdf.inputs['Metallic'].default_value = rough, metal
    if image is not None:
        tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
        tex.image = image
        tex.interpolation = 'Linear'
        mat.node_tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        # alpha > cutoff -> glTF alphaMode MASK: holes are cut out, the metal between them stays fully opaque. The perforation
        # cutoff is low (0.1) so mip-averaged texels at a distance (15-30 % metal) still read as solid sheet, not as a ghost.
        clip = mat.node_tree.nodes.new('ShaderNodeMath')
        clip.operation = 'GREATER_THAN'
        clip.inputs[1].default_value = cutoff
        mat.node_tree.links.new(tex.outputs['Alpha'], clip.inputs[0])
        mat.node_tree.links.new(clip.outputs['Value'], bsdf.inputs['Alpha'])
    mat.use_backface_culling = not double
    return mat


# --------------------------------------------------------------------------- geometry collector
class Parts:
    """bmesh per (group, material); a group is either the shell (root) or a door/hinge pivot (children)."""

    def __init__(self, uv_mats=('rail', 'door')):
        self.bms, self.uv_mats = {}, uv_mats

    def bm(self, group, mat):
        key = (group, mat)
        if key not in self.bms:
            bm = bmesh.new()
            if mat in self.uv_mats:
                bm.loops.layers.uv.new('UVMap')
            self.bms[key] = bm
        return self.bms[key]

    def _uv(self, bm, faces, uv):
        if bm.loops.layers.uv:
            layer = bm.loops.layers.uv.active
            for f in faces:
                for loop in f.loops:
                    loop[layer].uv = uv(loop.vert.co) if callable(uv) else uv

    def box(self, group, mat, c, s, bevel=0.0, uv=(.02, .5), segs=1):
        bm = self.bm(group, mat)
        verts = bmesh.ops.create_cube(bm, size=1.0)['verts']
        bmesh.ops.scale(bm, vec=Vector(s), verts=verts)
        bmesh.ops.translate(bm, vec=Vector(c), verts=verts)
        faces = list({f for v in verts for f in v.link_faces})
        if bevel > 0 and min(s) > 2.5 * bevel:
            edges = list({e for v in verts for e in v.link_edges})
            res = bmesh.ops.bevel(bm, geom=edges, offset=bevel, offset_type='OFFSET', segments=segs, affect='EDGES')
            faces = [g for g in res['faces']] + faces
            faces = [f for f in set(faces) if f.is_valid]
        self._uv(bm, faces, uv)

    def cyl(self, group, mat, c, r, length, axis='z', n=14):
        bm = self.bm(group, mat)
        rot = {'z': Matrix.Identity(4), 'x': Matrix.Rotation(math.pi / 2, 4, 'Y'), 'y': Matrix.Rotation(math.pi / 2, 4, 'X')}[axis]
        res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=n, radius1=r, radius2=r, depth=length,
                                    matrix=Matrix.Translation(Vector(c)) @ rot)
        self._uv(bm, list({f for v in res['verts'] for f in v.link_faces}), (.02, .5))

    def quad(self, group, mat, pts, want, uv):
        bm = self.bm(group, mat)
        vs = [Vector(p) for p in pts]
        if (vs[1] - vs[0]).cross(vs[2] - vs[0]).dot(Vector(want)) < 0:
            vs.reverse()
        f = bm.faces.new([bm.verts.new(p) for p in vs])
        layer = bm.loops.layers.uv.active if bm.loops.layers.uv else None
        for loop in f.loops:
            if layer is not None:
                loop[layer].uv = uv(loop.vert.co) if callable(uv) else uv

    def plate_with_holes(self, group, mat, rect, holes, z0, z1):
        """Roof slab: triangulated top and bottom with real openings, walls around the rim and every opening."""
        bm = self.bm(group, mat)

        def ring(r):
            return [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
        loops = [ring(rect)] + [ring(hh) for hh in holes]
        for level, up in ((z1, True), (z0, False)):
            edges = []
            for lp in loops:
                vs = [bm.verts.new((x, y, level)) for x, y in lp]
                edges += [bm.edges.new((vs[i], vs[(i + 1) % 4])) for i in range(4)]
            for f in [g for g in bmesh.ops.triangle_fill(bm, edges=edges, use_beauty=False)['geom'] if isinstance(g, bmesh.types.BMFace)]:
                if (f.normal.z > 0) != up:
                    f.normal_flip()
        for i, lp in enumerate(loops):
            for (ax, ay), (bx, by) in zip(lp, lp[1:] + lp[:1]):
                out = Vector((by - ay, -(bx - ax), 0)) * (1 if i == 0 else -1)
                self.quad(group, mat, [(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)], out, (.02, .5))

    def finish(self, mats, pivots):
        objs = []
        for (group, mat), bm in self.bms.items():
            piv = pivots.get(group)
            bmesh.ops.translate(bm, vec=-Vector(piv) if piv else Vector(), verts=bm.verts)
            bmesh.ops.scale(bm, vec=(.001, .001, .001), verts=bm.verts)
            name = f'{group}__{mat}'
            mesh = bpy.data.meshes.new(name)
            bm.to_mesh(mesh)
            bm.free()
            mesh.materials.append(mats[mat])
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.scene.collection.objects.link(obj)
            if piv:
                obj.parent = pivots_obj[group]
            objs.append(obj)
        return objs


pivots_obj = {}


def _empty(name, loc, **extras):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = 'PLAIN_AXES'
    e.location = Vector(loc) * .001
    for k, v in extras.items():
        e[k] = v
    bpy.context.scene.collection.objects.link(e)
    return e


# --------------------------------------------------------------------------- the rack
def build(key, out):
    s = RACKS[key]
    if s.get('open'):
        return build_open(key, out)
    w, d, h, u = s['w'], s['d'], s['h'], s['u']
    cw = s.get('lane', w)                        # cables, power strips and roof openings keep the places of a 600 mm cabinet
    fx.release()
    pivots_obj.clear()
    P = Parts()
    door_in = d / 2 - HANDLE - DOOR_T            # inner plane of both doors (|y|)
    fw = w / 2 - (8.0 if s['sides'] else 0.0)    # half-width of the frame
    post_w, post_d = 30.0, 50.0
    rail_h = u * RU

    # frame: corner uprights, base and top perimeter (the top/bottom side bars are the depth stays the rails hang from)
    for sx in (-1, 1):
        for sy in (-1, 1):
            P.box('shell', 'main', (sx * (fw - post_w / 2), sy * (door_in - post_d / 2), (h - 20) / 2),
                  (post_w, post_d, h - 20), bevel=3, segs=2)
    for sy in (-1, 1):
        for z, hh in ((20.0, 40.0), (h - 20 - 15, 30.0)):
            P.box('shell', 'main', (0, sy * (door_in - post_d / 2), z), (2 * fw - 2 * post_w, post_d, hh), bevel=2.5)
    for sx in (-1, 1):
        for z, hh in ((20.0, 40.0), (h - 20 - 15, 30.0)):
            P.box('shell', 'main', (sx * (fw - post_w / 2), 0, z), (post_w, 2 * door_in - 2 * post_d, hh), bevel=2.5)

    # rails: flange quads carry the EIA hole/number texture; the web keeps the L-section; brackets tie it to the stays
    rails = {}
    for name, sx, ry, web_dir in (('rail_fl', -1, -(d / 2 - FRONT_RAIL_OFF), 1), ('rail_fr', 1, -(d / 2 - FRONT_RAIL_OFF), 1),
                                  ('rail_rl', -1, d / 2 - REAR_RAIL_OFF, -1), ('rail_rr', 1, d / 2 - REAR_RAIL_OFF, -1)):
        cx = sx * HOLE_X
        x0, x1, z0, z1 = cx - FLANGE_W / 2, cx + FLANGE_W / 2, RAIL_Z0, RAIL_Z0 + rail_h
        for face_y, want, flip in ((ry - 1.0, (0, -1, 0), False), (ry + 1.0, (0, 1, 0), True)):
            P.quad('shell', 'rail', [(x0, face_y, z0), (x1, face_y, z0), (x1, face_y, z1), (x0, face_y, z1)], want,
                   lambda v, x0=x0, z0=z0, flip=flip: ((1 - (v.x - x0) / FLANGE_W) if flip else (v.x - x0) / FLANGE_W,
                                                       (v.z - z0) / (RAIL_ROWS * RU)))
        web_x = cx + sx * (FLANGE_W / 2 - 1.0)
        P.box('shell', 'rail', (web_x, ry + web_dir * 11.0, (z0 + z1) / 2), (2.0, 20.0, rail_h))
        for zz in (z0 - 17.0, z1 + 17.0):
            P.box('shell', 'main', (sx * (HOLE_X + fw - post_w / 2) / 2, ry, zz),
                  (fw - post_w / 2 - HOLE_X + 10, 6.0, 34.0), bevel=1.5)
        rails[name] = (cx, ry)

    # accessory channels (PDU / organiser mounting) in the rear corners
    chan_y = door_in - post_d - 20.0
    for sx in (-1, 1):
        if s['channels']:
            P.box('shell', 'dark', (sx * (fw - w / 2 + cw / 2 - 30.0), chan_y, RAIL_Z0 + rail_h / 2), (40.0, 40.0, rail_h), bevel=2.5)
        if cw < w:                               # what carries the channel and the cable manager in a wide cabinet
            for zz in (200.0, h / 2, h - 200.0):
                for y0 in (chan_y, -(d / 2 - 150.0)):
                    P.box('shell', 'dark', (sx * (cw / 2 - 10 + fw - post_w) / 2, y0, zz), (fw - post_w - cw / 2 + 10, 3.0, 40.0), bevel=.6)

    # roof with real cable openings + brush halves that leave an 18 mm cable gap
    holes = []
    if s['roof'] == 'apc':
        # Rear-corner brush entries. Slot zero is the aperture rack3d.ts routes
        # every top-exit cable through; Blender -Y is the runtime +Z front.
        slots = [(cw / 2 - 160, d / 2 - 200, 240, 130), (-(cw / 2 - 160), d / 2 - 200, 240, 130)]
        holes = slots
    else:  # 'strips': side cable entry via brush strips across the entire depth
        holes = [(sx * (w / 2 - 130), 0, 210, 2 * door_in - 120) for sx in (-1, 1)]
    hole_rects = [(cx - ww / 2, cy - dd / 2, cx + ww / 2, cy + dd / 2) for cx, cy, ww, dd in holes]
    # the slab top sits 1.2 mm under the envelope; a raised perimeter lip and dark seam lines (panel joints) bring it to h
    P.plate_with_holes('shell', 'main', (-w / 2, -door_in, w / 2, door_in), hole_rects, h - 20, h - 1.2)
    lip = 7.0
    for sy in (-1, 1):
        P.box('shell', 'main', (0, sy * (door_in - lip / 2), h - .6), (w, lip, 1.2))
    for sx in (-1, 1):
        P.box('shell', 'main', (sx * (w / 2 - lip / 2), 0, h - .6), (lip, 2 * door_in - 2 * lip, 1.2))
    seams = [(0, -150.0, w - 2 * lip, 1.6)] if s['roof'] == 'apc' else [(0, 0, 2 * (w / 2 - 235) - 4, 1.6)]  # joints between roof pieces
    seams += [(0, sy * (door_in - lip - 12), w - 2 * lip - 24, 1.4) for sy in (-1, 1)]                          # inset fold lines
    for cx, cy, sw, sd in seams:
        P.box('shell', 'dark', (cx, cy, h - 1.2 + .3), (sw, sd, .6))
    for i, (cx, cy, ww, dd) in enumerate(holes):
        along_x = ww >= dd
        gap = 18.0                                      # central brush gap: clears a routed data bundle
        for sgn in (-1, 1):
            if along_x:
                P.box('shell', 'dark', (cx, cy + sgn * (dd / 4 + gap / 4), h - 12),
                      (ww - 4, (dd - gap) / 2, 10), bevel=1.2)
            else:
                P.box('shell', 'dark', (cx + sgn * (ww / 4 + gap / 4), cy, h - 12),
                      ((ww - gap) / 2, dd - 4, 10), bevel=1.2)

    # side panels (V: removable, locking); Rittal ships without side panels. Latch hardware stays inside the w envelope.
    if s['sides']:
        for sx in (-1, 1):
            halves = ((h / 4 + 16.75, h / 2 - 36.5), (h * 3 / 4 - 16.75, h / 2 - 36.5)) if s['sides'] == 'split' else ((h / 2, h - 70),)
            for zc, tall in halves:
                P.box('shell', 'main', (sx * (w / 2 - 4.4), 0, zc), (7.2, 2 * door_in - 8, tall), bevel=2, segs=2)
            ly = -door_in + 45
            P.box('shell', 'dark', (sx * (w / 2 - 1.5), ly, h / 2 + 150), (3.0, 30, 78), bevel=1.2)      # lock escutcheon
            P.cyl('shell', 'dark', (sx * (w / 2 - 1.5), ly, h / 2 + 168), 8, 3, axis='x')               # key cylinder
            P.box('shell', 'main', (sx * (w / 2 - 1.5), ly, h / 2 + 130), (3.0, 20, 24), bevel=1.0)     # turn tab
            for zz in (110.0, h - 110.0):                                                                # edge latches
                P.box('shell', 'dark', (sx * (w / 2 - 1.5), ly, zz), (3.0, 24, 16), bevel=1.0)

    # casters + leveling feet below the frame (V: AR3100 has both; the cabinet 1991 mm height excludes them, see ledger)
    if s['casters']:
        for sx in (-1, 1):
            for sy in (-1, 1):
                cx, cy = sx * (w / 2 - 60), sy * (d / 2 - 70)
                P.box('casters', 'dark', (cx, cy, -4), (64, 64, 8), bevel=2, segs=2)                  # mounting plate
                P.box('casters', 'dark', (cx, cy, -14), (22, 22, 12), bevel=2)                        # swivel stem
                for fx_ in (-1, 1):
                    P.box('casters', 'dark', (cx + fx_ * 15, cy, -36), (4, 34, 46), bevel=1)          # fork legs
                P.cyl('casters', 'dark', (cx, cy, -44), 26, 18, axis='x', n=22)                      # wheel
                P.cyl('casters', 'main', (cx, cy, -44), 8, 26, axis='x', n=10)                       # hub / axle
                fx2, fy2 = sx * (w / 2 - 22), sy * (d / 2 - 28)
                P.cyl('feet', 'dark', (fx2, fy2, -20), 5, 36, n=8)                                   # threaded stem
                P.box('feet', 'dark', (fx2, fy2, -4), (30, 30, 8), bevel=1.5)                         # stem nut plate
                P.cyl('feet', 'dark', (fx2, fy2, -40), 18, 8, n=16)                                  # pad

    # doors
    perf = perf_image(s['perf'], s['main'])
    pivots = {}

    def door(group, side_y, sx_hinge, x_lo, x_hi, handle_x, rod, outer_handle=True):
        """Door leaf spanning x_lo..x_hi; hinge on the `sx_hinge` edge, skin faces `side_y` (-1 front, +1 rear).
        rod = number of locking points (0 none, 2 top/bottom, 4 adds two bolts on the latch stile)."""
        y_out = side_y * (d / 2 - HANDLE)
        y_in = y_out - side_y * DOOR_T                                  # inner skin
        y_mid = y_out - side_y * DOOR_T / 2
        piv_x = x_lo + 7 if sx_hinge < 0 else x_hi - 7
        pivots[group] = (piv_x, y_mid, h / 2)
        z0, z1, st = 30.0, h - 30.0, 40.0
        for sx0, sx1 in ((x_lo, x_lo + st), (x_hi - st, x_hi)):
            P.box(group, 'main', ((sx0 + sx1) / 2, y_mid, (z0 + z1) / 2), (sx1 - sx0, DOOR_T, z1 - z0), bevel=2.4, segs=2)
        for zz in (z0 + st / 2, z1 - st / 2):
            P.box(group, 'main', ((x_lo + x_hi) / 2, y_mid, zz), (x_hi - x_lo - 2 * st, DOOR_T, st), bevel=2.4, segs=2)
        px0, px1, pz0, pz1 = x_lo + st, x_hi - st, z0 + st, z1 - st
        P.quad(group, 'door', [(px0, y_mid, pz0), (px1, y_mid, pz0), (px1, y_mid, pz1), (px0, y_mid, pz1)], (0, -side_y, 0),
               lambda v: ((v.x - px0) / PERF_PITCH, (v.z - pz0) / (PERF_PITCH * math.sqrt(3))))
        lock_dir = 1 if handle_x > (x_lo + x_hi) / 2 else -1             # latch stile side
        if outer_handle:                                                  # base plate, lever, key cylinder (all inside the d envelope)
            P.box(group, 'dark', (handle_x, y_out + side_y * 2, h / 2), (36, 4, 160), bevel=1.5)
            P.box(group, 'dark', (handle_x, y_out + side_y * 9.5, h / 2 - 10), (20, 9, 104), bevel=3, segs=2)
            P.cyl(group, 'main', (handle_x, y_out + side_y * 5, h / 2 + 62), 8, 6, axis='y', n=14)
        else:                                                             # adjacent door: internal swing lever only (V)
            P.box(group, 'dark', (handle_x, y_in - side_y * 5, h / 2), (18, 8, 120), bevel=2)
            P.cyl(group, 'dark', (handle_x, y_in - side_y * 5, h / 2 + 70), 9, 8, axis='y', n=12)
        hx = x_lo + 14 if sx_hinge < 0 else x_hi - 14                      # hinge leaves: door side on the inner skin
        hdir = 1 if sx_hinge < 0 else -1
        for zz in (120.0, h / 3, 2 * h / 3, h - 120.0):
            P.cyl(group, 'dark', (piv_x, y_mid, zz), 6.5, 62, n=12)        # captive pin barrel
            P.box(group, 'dark', (hx + hdir * 6, y_in - side_y * 1.5, zz), (28, 3, 60), bevel=1.0)
            P.box('shell', 'dark', (piv_x, side_y * (door_in + 1.5), zz), (18, 11, 56), bevel=1.2)   # frame-side bracket
        if rod:                                                           # locking rod on the inner face of the latch stile (V: Rittal)
            lx = handle_x
            P.box(group, 'dark', (lx, y_in - side_y * 3, h / 2), (8, 6, h - 260), bevel=1)
            for zz in (150.0, h - 150.0):
                P.box(group, 'dark', (lx, y_in - side_y * 6, zz), (20, 12, 20), bevel=1.5)
            if rod >= 4:                                                  # four-point: side bolts into the latch-side post
                for zz in (h / 3, 2 * h / 3):
                    P.box(group, 'dark', (x_hi - 14 if lock_dir > 0 else x_lo + 14, y_in - side_y * 3, zz), (14, 6, 24), bevel=1)

    gap = 3.5                                                             # reveal between door leaf and frame / roof / base
    door('door_front', -1, -1, -w / 2 + gap, w / 2 - gap, w / 2 - 40, 4 if s['rod'] else 0)
    door('door_rear_l', 1, -1, -w / 2 + gap, -1.5, -22, 4 if s['rod'] else 0)
    door('door_rear_r', 1, 1, 1.5, w / 2 - gap, 22, 2 if s['rod'] else 0, outer_handle=not s['rod'])

    mats = {
        'main': _material(f'{key}-main', s['main'], s['main_rough'], s['main_metal']),
        'dark': _material(f'{key}-dark', s['dark'], .55, .45),
        'rail': _material(f'{key}-rail', (176, 180, 184), .45, .55, image=rail_image(), double=False),
        'door': _material(f'{key}-door', s['main'], .55, .35, image=perf, double=True, cutoff=0.1),
    }
    for g in pivots:
        pivots_obj[g] = _empty(g, pivots[g], hinge='left' if g in ('door_front', 'door_rear_l') else 'right', hinge_axis='y')
    objs = P.finish(mats, pivots) + list(pivots_obj.values())

    for name, (cx, ry) in rails.items():
        centres = [RAIL_Z0 + (k - 0.5) * RU for k in range(1, u + 1)]
        objs.append(_empty(name, (cx, ry, RAIL_Z0), ru_count=u, ru_pitch_mm=RU,
                           ru_centers_mm=[round(c, 3) for c in centres], hole_pitch_mm=[15.875, 15.875, 12.7],
                           hole_mm=HOLE_SQ, front=name.startswith('rail_f')))
    for sx, tag in ((-1, 'l'), (1, 'r')):
        objs.append(_empty(f'pdu_mount_{tag}', (sx * (fw - w / 2 + cw / 2 - 30.0), chan_y, RAIL_Z0 + rail_h / 2), height_mm=rail_h,
                           has_channel=bool(s['channels'])))
    for i, (cx, cy, ww, dd) in enumerate(holes):
        objs.append(_empty(f'roof_entry_{i}', (cx, cy, h), w_mm=ww, d_mm=dd))
    _export(objs, os.path.join(out) if os.path.isabs(out) else out)


def build_open(key, out):
    """Four-post open frame: posts, cross bars and side bars, rails on the same planes as in a cabinet, no doors and no panels."""
    s = RACKS[key]
    w, d, h, u, lane = s['w'], s['d'], s['h'], s['u'], s['lane']
    fx.release()
    pivots_obj.clear()
    P, rail_h = Parts(), u * RU
    front, rear = -(d / 2 - FRONT_RAIL_OFF), d / 2 - REAR_RAIL_OFF   # the faces units are screwed to
    x_in, x_out, deep = HOLE_X - FLANGE_W / 2, w / 2, 48.0
    rails = {}
    for name, sx, ry, back in (('rail_fl', -1, front, 1), ('rail_fr', 1, front, 1), ('rail_rl', -1, rear, -1), ('rail_rr', 1, rear, -1)):
        cx = sx * HOLE_X
        x0, x1 = cx - FLANGE_W / 2, cx + FLANGE_W / 2
        for face_y, want, flip in ((ry - back * 1.0, (0, -back, 0), False), (ry + back * 1.0, (0, back, 0), True)):
            P.quad('shell', 'rail', [(x0, face_y, RAIL_Z0), (x1, face_y, RAIL_Z0), (x1, face_y, RAIL_Z0 + rail_h), (x0, face_y, RAIL_Z0 + rail_h)], want,
                   lambda v, x0=x0, flip=flip != (back < 0): ((1 - (v.x - x0) / FLANGE_W) if flip else (v.x - x0) / FLANGE_W, (v.z - RAIL_Z0) / (RAIL_ROWS * RU)))
        # the folded post: a broad face beside the holes, its outer side, and a lip at the back
        x_mid = HOLE_X + FLANGE_W / 2
        P.box('shell', 'main', (sx * (x_mid + x_out) / 2, ry + back * 1.25, h / 2), (x_out - x_mid, 2.5, h), bevel=.6)
        P.box('shell', 'main', (sx * (x_out - 1.25), ry + back * deep / 2, h / 2), (2.5, deep, h), bevel=.6)
        P.box('shell', 'main', (sx * (x_out - 9), ry + back * (deep - 1.25), h / 2), (18, 2.5, h), bevel=.6)
        for z0, z1 in ((0, RAIL_Z0), (RAIL_Z0 + rail_h, h)):             # above and below the holes the face is whole
            P.box('shell', 'main', (cx, ry + back * 1.25, (z0 + z1) / 2), (FLANGE_W, 2.5, z1 - z0))
        for zz in (26.0, h - 26.0):                                       # bolts of the cross bars
            for bx in (x_out - 18, x_out - 42):
                P.cyl('shell', 'dark', (sx * bx, ry - back * 1.6, zz), 5.5, 3.2, axis='y', n=6)
        rails[name] = (cx, ry)
    for ry, back in ((front, 1), (rear, -1)):
        for zz, tall in ((RAIL_Z0 / 2 - 2, RAIL_Z0 - 6), (h - 47, 92)):   # cross bars, folded to an angle
            P.box('shell', 'main', (0, ry + back * 1.25, zz), (2 * x_in + 2, 2.5, tall), bevel=.6)
            P.box('shell', 'main', (0, ry + back * 20, zz + (tall / 2 - 1.25) * (1 if zz > h / 2 else -1)), (2 * x_in + 2, 38, 2.5), bevel=.6)
    for sx in (-1, 1):
        for zz in (36.0, h - 42.0):                                       # side bars between the posts
            P.box('shell', 'main', (sx * (x_out - 4), (front + rear) / 2, zz), (2.5, rear - front - 2 * deep + 12, 64), bevel=.6)
            P.box('shell', 'main', (sx * (x_out - 16), (front + rear) / 2, zz + (31 if zz > h / 2 else -31)), (24, rear - front - 2 * deep + 12, 2.5), bevel=.6)
        # cable manager at the side of the front post: back plate with the trough the app draws in front of it, held at four heights
        P.box('shell', 'main', (sx * (x_out + lane / 2 - 12) / 2, front + 127, RAIL_Z0 + rail_h / 2), (lane / 2 - 12 - x_out, 2.0, rail_h - 90), bevel=.5)
        for k in range(4):
            zz = 160 + k * (h - 320) / 3
            P.box('shell', 'dark', (sx * (x_out - 2), front + 87, zz), (3.0, 82, 26), bevel=.8)
            P.box('shell', 'dark', (sx * (lane / 2 - 78), rear + 17, zz), (60, 34, 4), bevel=.8)   # arm of the power strip
    mats = {'main': _material(f'{key}-main', s['main'], s['main_rough'], s['main_metal']), 'dark': _material(f'{key}-dark', s['dark'], .55, .45),
            'rail': _material(f'{key}-rail', s['main'], s['main_rough'], s['main_metal'], image=rail_image(zinc=(*(c / 255 for c in s['main']), 1.0), ink=(.75, .76, .77, 1.0)))}
    objs = P.finish(mats, {})
    for name, (cx, ry) in rails.items():
        objs.append(_empty(name, (cx, ry, RAIL_Z0), ru_count=u, ru_pitch_mm=RU, ru_centers_mm=[round(RAIL_Z0 + (k - .5) * RU, 3) for k in range(1, u + 1)],
                           hole_pitch_mm=[15.875, 15.875, 12.7], hole_mm=HOLE_SQ, front=name.startswith('rail_f')))
    _export(objs, out)


def _export(objs, path):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=path, use_selection=True, export_format='GLB', export_apply=True, export_yup=True,
                              export_image_format='AUTO', export_extras=True, export_meshopt_compression_enable=True)
    print('wrote', path, os.path.getsize(path), 'bytes')
    fx.release()


BUILDERS = {f'rack-{k}': (lambda out, k=k: build(k, out), os.path.join(*RACKS[k]['out'].split('/'))) for k in RACKS}
