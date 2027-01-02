"""Fidelity standard (Blender half): geometry builder, port primitives, vendor skins.

Imported by `fidelity_devices.py`; `fidelity_spec.py` holds the shared data and
`fidelity_textures.py` draws the textures (generated locally, git-ignored). See FIDELITY.md.

Rules every primitive follows
  * no booleans: openings are real holes in a triangulated face plate and every
    opening gets its own walls and back wall;
  * no coplanar faces: raised parts stand 0.3-0.8 mm proud of what is behind
    them, hidden back faces are never emitted;
  * a bezel is always narrower than the port pitch it is used at;
  * small parts point their UVs at one palette swatch, so a whole device is
    three draw calls: `face` (atlas), `shell` (plain powder coat), `detail`
    (palette: connectors, LEDs, ears, modules).
Lengths are millimetres here; `Model.finish` scales to metres. Front panels sit
at -Y (side=-1), rear panels at +Y (side=+1); +X right, +Z up.
"""
import gc
import math
import os
import sys
import traceback
from itertools import pairwise

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fidelity_spec as spec

PACK = None  # the pack entry of the device that is being built (fidelity_devices sets it), None for a module or an enclosure
TEX_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'textures')


# ─── polygon helpers (all in the panel's x/z plane, counter-clockwise) ───────
def ccw(poly):
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1]))
    return poly if area > 0 else poly[::-1]


def rect_poly(x, z, w, h, chamfer=0.0):
    a, b = w / 2, h / 2
    c = min(chamfer, a, b)
    pts = [(-a + c, -b), (a - c, -b), (a, -b + c), (a, b - c), (a - c, b), (-a + c, b), (-a, b - c), (-a, -b + c)]
    if not c:
        pts = [(-a, -b), (a, -b), (a, b), (-a, b)]
    return ccw([(x + px, z + pz) for px, pz in pts])


def circle_poly(x, z, r, n=16):
    return [(x + r * math.cos(2 * math.pi * i / n), z + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def stadium_poly(x, z, w, h, n=6):
    """Slot with semicircular ends (w >= h)."""
    r, half = h / 2, (w - h) / 2
    pts = [(x + half + r * math.sin(math.pi * i / n), z + r * math.cos(math.pi * i / n)) for i in range(n + 1)]
    pts += [(x - half - r * math.sin(math.pi * i / n), z - r * math.cos(math.pi * i / n)) for i in range(n + 1)]
    return ccw(pts)


def rj45_poly(x, z, w, h, notch_w=3.4, notch_h=1.3):
    """RJ45 opening: body rectangle with the plug-latch notch above its centre."""
    a, b, n = w / 2, h / 2, notch_w / 2
    return [(x - a, z - b), (x + a, z - b), (x + a, z + b), (x + n, z + b), (x + n, z + b + notch_h),
            (x - n, z + b + notch_h), (x - n, z + b), (x - a, z + b)]


def _within(p, loop):
    """Is the point inside the closed loop."""
    inside = False
    for (x0, y0), (x1, y1) in zip(loop, [*loop[1:], loop[0]]):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < (x1 - x0) * (p[1] - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


# ─── geometry accumulator ────────────────────────────────────────────────────
class Model:
    """Collects faces per (material, part) in mm and emits one object each."""

    def __init__(self, prefix, sku):
        self.prefix, self.sku, self.meshes, self.part = prefix, sku, {}, None
        self.controls = []  # every button, pinhole and display drawn: `finish` makes the ones without a hook of their own work
        self.inlets = []  # every fixed power inlet drawn, for its `inlet_N` hook
        self.sockets, self.rear_parts = [], {}  # every connector drawn and every kind of part on the rear: `finish` hooks and records them
        self.empties, self.leds = [], []  # interaction hooks: named empties + LED quads (see FIDELITY.md)
        self.vertex_groups = []  # drawn geometry groups, tagged as `_CAGEIDX` for visual regression
        self._group_start = {}
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
        for material in list(bpy.data.materials):
            if not material.users:
                bpy.data.materials.remove(material)

    def _bm(self, mat):
        key = (mat, self.part)
        if key not in self.meshes:
            bm = bmesh.new()
            bm.loops.layers.uv.new('UVMap')
            self.meshes[key] = bm
        return self.meshes[key]

    def face(self, mat, pts, uv, want=None):
        pts = [Vector(p) for p in pts]
        normal = sum(((a - pts[0]).cross(b - pts[0]) for a, b in pairwise(pts[1:])), Vector())
        if want is not None and normal.dot(want) < 0:
            pts.reverse()
        bm = self._bm(mat)
        f = bm.faces.new([bm.verts.new(p) for p in pts])
        layer = bm.loops.layers.uv.active
        for loop in f.loops:
            loop[layer].uv = uv(*loop.vert.co) if callable(uv) else uv
        return f

    def quad(self, sw, pts, want=None):
        return self.face('detail', pts, spec.swatch_uv(sw), want)

    def fill(self, mat, loops, level, nsign, uv, plane='y'):
        """Triangulate an outer loop with holes lying in one plane (y=level or z=level)."""
        bm = self._bm(mat)
        axis = 1 if plane == 'y' else 2
        # a constrained Delaunay triangulation, then what lies in the outer loop and in no hole. bmesh's triangle_fill
        # left a triangle over a port or a gap in the plate on a few panels
        pts, edges = [], []
        for loop in loops:
            n = len(pts)
            pts += [Vector((a, b)) for a, b in loop]
            edges += [(n + i, n + (i + 1) % len(loop)) for i in range(len(loop))]
        flat, _, tris, *_ = delaunay_2d_cdt(pts, edges, [], 0, 1e-5)
        vs, faces = {}, []
        for tri in tris:
            c = sum((flat[i] for i in tri), Vector((0, 0))) / 3
            if sum(_within(c, loop) for loop in loops) % 2 == 0:
                continue
            for i in tri:
                if i not in vs:
                    a, b = flat[i]
                    vs[i] = bm.verts.new((a, level, b) if plane == 'y' else (a, b, level))
            faces.append(bm.faces.new([vs[i] for i in tri]))
        for f in faces:
            f.normal_update()
        bmesh.ops.reverse_faces(bm, faces=[f for f in faces if f.normal[axis] * nsign < 0])
        layer = bm.loops.layers.uv.active
        for f in faces:
            for loop in f.loops:
                loop[layer].uv = uv(*loop.vert.co) if callable(uv) else spec.swatch_uv(uv) if isinstance(uv, str) else uv
        return faces

    def wall(self, sw, loop, y0, y1, inward):
        """Strip of quads along `loop` between two y levels, facing into (hole) or out of (skirt) the loop."""
        for (x0, z0), (x1, z1) in zip(loop, loop[1:] + loop[:1]):
            dx, dz = x1 - x0, z1 - z0
            n = Vector((-dz, 0, dx) if inward else (dz, 0, -dx))
            self.quad(sw, [(x0, y0, z0), (x1, y0, z1), (x1, y1, z1), (x0, y1, z0)], n)

    def box(self, sw, c, s, skip=''):
        """Axis-aligned box centred on c; `skip` lists hidden faces like '-y +z'."""
        (cx, cy, cz), (hx, hy, hz) = c, (s[0] / 2, s[1] / 2, s[2] / 2)
        sides = {'-x': (-1, 0, 0), '+x': (1, 0, 0), '-y': (0, -1, 0), '+y': (0, 1, 0), '-z': (0, 0, -1), '+z': (0, 0, 1)}
        for tag, n in sides.items():
            if tag in skip:
                continue
            u = (0, 0, 1) if n[2] == 0 else (1, 0, 0)
            v = Vector(n).cross(Vector(u))
            corners = [(cx + n[0] * hx + (a * u[0] * hx + b * v[0] * hx), cy + n[1] * hy + (a * u[1] * hy + b * v[1] * hy),
                        cz + n[2] * hz + (a * u[2] * hz + b * v[2] * hz)) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            self.quad(sw, corners, Vector(n))

    def frustum(self, sw_side, sw_top, x, y, z, r0, r1, height, side, n=10):
        """Disc-shaped part (button, LED, screw head) standing `height` out of the plane y, outward = side."""
        ring0 = [(x + r0 * math.cos(2 * math.pi * i / n), z + r0 * math.sin(2 * math.pi * i / n)) for i in range(n)]
        ring1 = [(x + r1 * math.cos(2 * math.pi * i / n), z + r1 * math.sin(2 * math.pi * i / n)) for i in range(n)]
        y1 = y + side * height
        for i in range(n):
            (a0, b0), (a1, b1), (c0, d0), (c1, d1) = ring0[i], ring0[(i + 1) % n], ring1[i], ring1[(i + 1) % n]
            mid = ((a0 + a1) / 2 - x, 0, (b0 + b1) / 2 - z)
            self.quad(sw_side, [(a0, y, b0), (a1, y, b1), (c1, y1, d1), (c0, y1, d0)], Vector(mid))
        self.face('detail', [(a, y1, b) for a, b in ring1], spec.swatch_uv(sw_top), Vector((0, side, 0)))

    # ─── interaction hooks ───────────────────────────────────────────────────
    def empty(self, name, x, y, z, **extras):
        """Named anchor (mm) exported as a glTF node with `extras`; consumers find ports/buttons/screens by name."""
        self.empties.append((name, (x, y, z), extras))

    def led_quad(self, name, p, x, z, w=1.5, h=.9, sw='led-off', **extras):
        """A flat LED quad on plane `p` (merged into the single `leds` mesh, 4 vertices per LED, vertex attribute
        `_LEDIDX` = index) plus the empty `name` at its centre carrying `led_index`."""
        y = p.out(.12)
        idx = len(self.leds)
        pts = [(x - w / 2, y, z - h / 2), (x + w / 2, y, z - h / 2), (x + w / 2, y, z + h / 2), (x - w / 2, y, z + h / 2)]
        self.leds.append((pts, sw, Vector((0, p.side, 0))))
        self.empty(name, x, y, z, led_index=idx, w_mm=w, h_mm=h, **extras)

    def begin_group(self):
        """Remember each material bucket's vertex cursor before drawing one part group."""
        self._group_start = {key: len(bm.verts) for key, bm in self.meshes.items()}

    def end_group(self, index):
        """Tag vertices added since begin_group, allowing merged geometry to remain countable."""
        for key, bm in self.meshes.items():
            start = self._group_start.get(key, 0)
            if len(bm.verts) > start:
                self.vertex_groups.append((key, start, len(bm.verts), index))

    # ─── export ──────────────────────────────────────────────────────────────
    def wire_controls(self):
        """Hooks for the buttons and the display that were drawn without one (`btn_<action>`, `scr_main`), so that nothing on a panel is
        mere decoration. A chassis only: the parts of a module belong to no device of their own."""
        if self.sku.get('prefix') != self.prefix:
            return
        have = [(n, e) for n, e, _ in self.empties if n.startswith(('btn_', 'scr_'))]
        free = [c for c in self.controls if not any(n[:3] == c[0] and abs(e[0] - c[2]) < 8 and abs(e[2] - c[3]) < 8 and (e[1] < 0) == (c[1].side < 0) for n, e in have)]
        screens = [c for c in self.controls if c[0] == 'scr']
        if screens and not any(n == 'scr_main' for n, _ in have):
            _, p, x, z, w, h, _ = screens[0]
            self.empty('scr_main', x, p.y, z, kind=self.sku.get('screen_kind', 'lcm'), w_mm=w, h_mm=h, plane='front' if p.side < 0 else 'rear')
        keys = [c for c in free if c[0] == 'btn' and not c[6]]
        names = {}
        at = screens[0] if screens else next(((None, None, e[0], e[2]) for n, e in have if n == 'scr_main'), None)
        if at and len(keys) >= 4:  # the four nearest to the display turn its pages; the function of each key is UNVERIFIED unless the spec names it
            near = sorted(keys, key=lambda c: math.hypot(c[2] - at[2], c[3] - at[3]))[:4]
            row = max(c[3] for c in near) - min(c[3] for c in near) < 3
            for c, action in zip(sorted(near, key=lambda c: (c[2], -c[3])), ('esc', 'up', 'down', 'ok') if row else ('up', 'down', 'ok', 'esc')):
                names[id(c)] = action
        used = {n for n, _ in have}
        for c in free:
            if c[0] != 'btn':
                continue
            action = c[6] or names.get(id(c)) or self.sku.get('button_action') or ('power' if at and 'btn_power' not in used else 'unknown')
            name, k = f'btn_{action}', 2
            while name in used:
                name, k = f'btn_{action}_{k}', k + 1
            used.add(name)
            self.empty(name, c[2], c[1].y, c[3], action=action, w_mm=max(6.0, c[4]), h_mm=max(6.0, c[5]), plane='front' if c[1].side < 0 else 'rear')

    def wire_inlets(self):
        """`inlet_N` for the supplies that are built in: the app plugs cord N there. The first is the one furthest to +x, the side of feed A.
        A supply in a bay brings its own inlet unless the tray holds the studs, an external adapter ends in the barrel jack."""
        if self.sku.get('prefix') != self.prefix or not PACK or any(n.startswith('inlet_') for n, _, _ in self.empties):
            return
        supply = PACK.get('power_supply') or {}
        bays = any(s['slot_type'] == 'psu' for s in PACK.get('slots') or [])
        if supply.get('kind') == 'external-adapter' or bays and not any(i[1] == 'dc-studs' for i in self.inlets):
            return
        family = 'dc-' if bays or supply.get('input') == 'dc' else 'iec-'
        for n, (p, kind, x, z, facts) in enumerate(sorted((i for i in self.inlets if i[1].startswith(family)), key=lambda i: (-i[0].side, -i[2], -i[3])), 1):
            self.empty(f'inlet_{n}', x, p.y, z, type=kind, ordinal=n, plane=p.name, **facts)

    def wire_ports(self):
        """`port_NNN` hooks for a chassis whose spec lists none: each pack interface, in pack order, takes the next connector of its
        kind in drawing order (management ports take what the data ports leave). Every port hook learns how deep its connector is."""
        if self.sku.get('prefix') != self.prefix:
            return
        if PACK and not any(n.startswith('port_') for n, _, _ in self.empties):
            boards = any(s.get('default_module') for s in PACK.get('slots') or [] if s['slot_type'] not in ('psu', 'fan'))
            free, ports = list(self.sockets), [] if boards else spec.pack_ports(PACK)  # the boards the app seats bring the ports with them
            for n, (ifname, ptype, role) in sorted(enumerate(ports, 1), key=lambda t: 'mgmt' in t[1][2] or 'management' in t[1][2]):
                if ptype == 'wifi':  # a radio has no connector: it is anchored at the middle of the top
                    self.empty(f'port_{n:03d}', 0, 0, self.sku['H'] / 2, type='radio', pack_type=ptype, ordinal=n, ifname=ifname, virtual=True, plane='top')
                    continue
                kinds = spec.connectors(ifname, ptype, role)
                s = next((s for kind in kinds for s in free if s['kind'] == kind), None)
                if s is None:
                    print(f"NOPORT {self.prefix} {ifname} ({ptype}): no connector of that kind is drawn", flush=True)
                    continue
                free.remove(s)
                extra = {'role': role} if role else {}
                self.empty(f'port_{n:03d}', s['x'], s['p'].y, s['z'], type=ptype if s['kind'] == 'sfp' and ptype != 'gpon' else s['kind'], pack_type=ptype,
                           ordinal=n, ifname=ifname, plane=s['p'].name, **extra)
                self.port_leds(n, s)
        for name, (x, _, z), extras in self.empties:
            if name.startswith('port_') and not extras.get('virtual'):
                off = 5 if extras.get('cage') == 'osfp' else 1  # a twin-port OSFP cage has a port in each half
                near = [s for s in self.sockets if abs(s['x'] - x) < off and abs(s['z'] - z) < 1 and s['p'].name == extras.get('plane')]
                if near:
                    extras['recess_mm'] = round(near[-1]['depth'], 1)

    def port_leds(self, n, s):
        """The lights of port `n`: two in the windows of a jack, one beside a cage (above it, else below, where nothing else is drawn)."""
        p = Plane(self, s['top'], s['p'].side) if s['p'].outset > 0 else s['p']
        more = {'plane': s['p'].name, 'port': f'port_{n:03d}'}
        if s['kind'] == 'rj45':
            for sign, kind in ((-1, 'link'), (1, 'act')):
                self.led_quad(f'led_p{n:03d}_{kind}', p, s['x'] + sign * 4.0, s['z'] + 3.99, scheme='rj45-2led', **more)
        elif s['kind'] in ('sfp', 'qsfp'):
            off = max(6.0, s['h'] / 2 + 1.0)
            z = next((z for z in (s['z'] + off, s['z'] - off) if abs(z) < self.sku['H'] / 2 - .6 and not any(
                o['p'].side == s['p'].side and abs(o['x'] - s['x']) < o['w'] / 2 + .8 and abs(o['z'] - z) < o['h'] / 2 + .45 for o in self.sockets)), s['z'] + off)
            self.led_quad(f'led_p{n:03d}_link', p, s['x'], z, 1.6, .9, scheme='sfp-1led', **more)

    def finish(self, materials, names=None):
        """Create one scene object per (material, part), scaled to metres. Returns the objects."""
        self.wire_controls()
        self.wire_ports()
        self.wire_inlets()
        objs = []
        led_bm_key = None
        if self.leds:
            keep, self.part = self.part, 'leds'
            for pts, sw, normal in self.leds:
                self.quad(sw, pts, normal)
            self.part = keep
            led_bm_key = ('detail', 'leds')
            bm = self.meshes[led_bm_key]
            layer = bm.verts.layers.float.new('_LEDIDX')
            bm.verts.ensure_lookup_table()
            for i, v in enumerate(bm.verts):
                v[layer] = float(i // 4)
        group_layers = {}
        group_ranges = {}
        for key, start, end, index in self.vertex_groups:
            group_ranges.setdefault(key, []).append((start, end, index))
        for key, ranges in group_ranges.items():
            bm = self.meshes[key]
            layer = group_layers[key] = bm.verts.layers.float.new('_CAGEIDX')
            for vertex_index, vertex in enumerate(bm.verts):
                for start, end, index in ranges:
                    if start <= vertex_index < end:
                        vertex[layer] = float(index)
                        break
        for (mat, part), bm in self.meshes.items():
            bmesh.ops.scale(bm, vec=(.001, .001, .001), verts=bm.verts)
            name = part or (names or {}).get(mat) or f'{self.prefix}-{mat}'
            mesh = bpy.data.meshes.new(name)
            bm.to_mesh(mesh)
            bm.free()
            mesh.materials.append(materials[mat])
            obj = bpy.data.objects.new(name, mesh)
            if mat == 'face' and part is None and self.sku.get('prefix') == self.prefix:  # what the standard's test cannot measure in packed geometry
                obj['atlas_px_mm'] = round(spec.atlas(self.sku)['s'], 2)
                if self.sku.get('front_access'):
                    obj['front_access'] = self.sku['front_access']
                obj['rear_parts'] = ' '.join(f'{k}:{n}' for k, n in sorted(self.rear_parts.items()))
            bpy.context.scene.collection.objects.link(obj)
            objs.append(obj)
        for name, loc, extras in self.empties:
            obj = bpy.data.objects.new(name, None)
            obj.empty_display_type = 'PLAIN_AXES'
            obj.location = Vector(loc) * .001
            for key, value in extras.items():
                obj[key] = value
            bpy.context.scene.collection.objects.link(obj)
            objs.append(obj)
        return objs


class Plane:
    """A plane of constant y that parts stand on: side=-1 faces the front, +1 the rear."""

    def __init__(self, m, y, side):
        self.m, self.y, self.side = m, y, side
        self.name = 'front' if side < 0 else 'rear'

    def mark(self, kind):
        """Count a part on the rear of the device (`rear_parts` of the exported face)."""
        if self.side > 0:
            self.m.rear_parts[kind] = self.m.rear_parts.get(kind, 0) + 1

    def out(self, d):
        return self.y + self.side * d

    def inn(self, d):
        return self.y - self.side * d

    @property
    def back(self):
        """Face token of a box on this plane that points into the chassis (never visible)."""
        return '+y' if self.side < 0 else '-y'

    @property
    def ends(self):
        return '+y -y'


def _separate_holes(holes, web=.3):
    """Pull partly overlapping hole loops apart along the smaller overlap axis (vertex clamp at the mid line, `web` mm
    left between them): triangle_fill reads overlapping loops as even-odd and leaves a skin over the shared strip, which
    covered port hooks. A loop inside another one (cages drawn in a card slot) is dropped: the slot is already open and an
    inner loop would re-fill an island there. Returns the surviving loops."""
    def bb(h):
        return [min(a for a, _ in h), min(b for _, b in h), max(a for a, _ in h), max(b for _, b in h)]
    boxes = [bb(h) for h in holes]
    inside = set()
    for i in range(len(holes)):
        for j in range(len(holes)):
            a, b = boxes[i], boxes[j]
            if i != j and j not in inside and a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3] and (a != b or i > j):
                inside.add(i)
    holes = [h for i, h in enumerate(holes) if i not in inside]
    boxes = [bb(h) for h in holes]
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            a, b = boxes[i], boxes[j]
            ox, oz = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if ox <= 0 or oz <= 0:
                continue
            k = 0 if ox <= oz else 1
            (lo, hi) = (i, j) if a[k] + a[k + 2] <= b[k] + b[k + 2] else (j, i)
            mid = (min(boxes[lo][k + 2], boxes[hi][k + 2]) + max(boxes[lo][k], boxes[hi][k])) / 2
            for idx, cut, side in ((lo, mid - web / 2, -1), (hi, mid + web / 2, 1)):
                holes[idx][:] = [tuple(min(v, cut) if (side < 0 and n == k) else max(v, cut) if (side > 0 and n == k) else v
                                       for n, v in enumerate(pt)) for pt in holes[idx]]
                boxes[idx] = bb(holes[idx])
    return holes


class Panel(Plane):
    """A front or rear plate: collects holes, then builds the textured plate and its skirt."""

    def __init__(self, m, y, side, uv, W, H, skirt=2.0, chamfer=.8, outset=0.0):
        super().__init__(m, y, side)
        self.uv, self.W, self.H, self.skirt, self.outset, self.holes = uv, W, H, skirt, outset, []
        self.outer = rect_poly(0, 0, W, H, chamfer=chamfer)

    def hole(self, poly):
        self.holes.append(ccw(poly))
        return self.holes[-1]

    def build(self):
        outer = self.outer
        holes = _separate_holes(self.holes)
        for s in self.m.sockets:  # a connector drawn inside a larger opening has no plate of its own around it: not a socket
            if s['p'] is self and not any(h is s['hole'] for h in holes):
                s['depth'] = 0
        self.plate(outer, holes)
        for (x0, z0), (x1, z1) in zip(outer, outer[1:] + outer[:1]):
            dx, dz = x1 - x0, z1 - z0
            self.m.quad('psu-body', [(x0, self.y, z0), (x1, self.y, z1),
                                     (x1, self.inn(self.skirt), z1), (x0, self.inn(self.skirt), z0)],
                        Vector((dz, 0, -dx)))

    def plate(self, outer, holes):
        self.m.fill('face', [outer] + holes, self.y, self.side, self.uv)


class Card(Panel):
    """The face of a board: a plain plate of its own, set into an opening of the shelf."""

    def __init__(self, m, y, x, z, w, h, sw='blank-plate'):
        super().__init__(m, y, -1, None, w, h, skirt=1.0)
        self.outer, self.sw = rect_poly(x, z, w, h), sw

    def plate(self, outer, holes):
        self.m.fill('detail', [outer] + holes, self.y, self.side, self.sw)


# ─── port primitives ─────────────────────────────────────────────────────────
def _opening(p, poly, x, z, w, h, ring_sw, proud, depth, wall_sw='cavity-wall', back_sw='cavity', kind='opening'):
    """Recessed frame, cavity walls and back wall within the permitted envelope."""
    p.mark(kind)
    outer = rect_poly(x, z, w, h)
    recessed = p.outset <= 0
    cut = p.hole(outer if recessed else poly)
    hole = ccw(poly) if recessed else cut
    top = p.inn(.1) if recessed else p.out(min(proud, p.outset))
    p.m.fill('detail', [outer, hole], top, p.side, ring_sw)
    p.m.wall(ring_sw, outer, p.y, top, inward=False)
    p.m.wall(wall_sw, hole, top, p.inn(depth), inward=True)
    p.m.fill('detail', [hole], p.inn(depth), p.side, back_sw)
    p.m.sockets.append({'kind': kind, 'p': p, 'x': x, 'z': z, 'w': w, 'h': h, 'top': top, 'depth': depth, 'hole': cut})
    return top


def led(p, x, z, sw='led-off', r=.95, proud=.45):
    """Status / power / fan LED: a small domed lens (emissive swatch when lit)."""
    base = p.y
    if isinstance(p, Panel) and p.outset <= 0:
        p.hole(circle_poly(x, z, r * 1.08, 10))
        base = p.inn(proud + .1)
    p.m.frustum(sw, sw, x, base, z, r, r * .72, proud, p.side, n=8)


def button(p, x, z, r=2.4, action=None):
    p.m.controls.append(('btn', p, x, z, r * 2, r * 2, action))
    base = p.y
    if isinstance(p, Panel) and p.outset <= 0:
        p.hole(circle_poly(x, z, r * 1.08, 16))
        base = p.inn(1.0)
    p.m.frustum('button', 'button', x, base, z, r, r * .82, .9, p.side, n=14)


def screw(p, x, z, r=1.6, proud=.7):
    base = p.y
    if isinstance(p, Panel) and p.outset <= 0:
        p.hole(circle_poly(x, z, r * 1.08, 12))
        base = p.inn(proud + .1)
    p.m.frustum('screw', 'screw', x, base, z, r, r * .85, proud, p.side, n=10)
    top = base + p.side * (proud + .05)
    p.m.box('screw-slot', (x, top, z), (r * 1.5, .1, .35), skip=p.back)


def rj45(p, x, z, w=11.9, h=9.1, leds=None, surround=None, contacts=True):
    """8P8C jack: shielded frame, latch notch, comb-and-contacts hint, optional link/activity LED windows."""
    t, nh = .65, 1.3
    ow, oh = w - 2 * t, h - 2 * t - nh
    poly = rj45_poly(x, z + (h / 2 - t - nh - oh / 2), ow, oh, notch_h=nh)
    _opening(p, poly, x, z, w, h, surround or 'nickel', .6, 8.0, kind='console' if surround else 'rj45' if contacts else 'rj11')
    if contacts:
        for i in range(8):
            cx = x + (i - 3.5) * 1.02
            p.m.box('contact-gold', (cx, p.inn(5.2), z + h / 2 - t - nh - .5), (.38, 3.4, .9), skip='+y -y +z')
        p.m.box('jack-tongue', (x, p.inn(5.6), z - h / 2 + t + .4), (ow - 1.2, 5.2, .8), skip='-z +y')
    ring_y = p.inn(.1) if p.outset <= 0 else p.out(min(.6, p.outset))
    for sign in (-1, 1):  # dark LED window per jack corner (same spot as the hooked led_pNNN_* quads: x +-4.0, z +3.99)
        p.m.box('cavity', (x + sign * 4.0, ring_y, z + h / 2 - t * .55 - .2), (2.3, .12, 1.2), skip=p.back)
        p.m.box('nickel-dark', (x + sign * (w / 2 - t * .5), ring_y, z - h / 2 + 2.0), (t * .9, .14, 2.6), skip=p.back)  # shield tab
    for sign, sw in zip((-1, 1), leds or ()):
        y = p.inn(.05) if p.outset <= 0 else p.out(min(.75, p.outset))
        p.m.box(sw, (x + sign * (w / 2 - t - 1.3), y, z + h / 2 - t * .55 - .2), (1.5, .1, .9), skip=p.back)


SFP_OPEN = (13.8, 8.8)  # SFF-8432 body 13.55 x 8.55 mm (V) + 0.25 mm clearance: derived, not a standard figure


def sfp_cage(p, x, z, w=SFP_OPEN[0], h=SFP_OPEN[1], quad=False, populated=None, pull='pull-blue', depth=11.0, lite=False):
    """SFP / SFP+ / SFP28 (quad=False) or QSFP / QSFP28 / QSFP-DD (quad=True) cage.
    Metal lip frame, dark interior with EMI spring fingers and a card-edge slot at
    the back; `populated` = 'lc' or 'dac' seats a transceiver with a pull tab. `lite` keeps the frame, cavity and
    transceiver but drops the spring fingers, card-edge slot, bore ring detail and pull tab (dense line cards)."""
    t = .4
    poly = rect_poly(x, z, w - 2 * t, h - 2 * t, chamfer=0 if lite else .7)
    top = _opening(p, poly, x, z, w, h, 'cage', .5, depth, kind='qsfp' if quad else 'sfp')
    fingers = 7 if quad else 5
    for s in (() if lite else (1, -1)):
        edge = z + s * (h / 2 - t)
        for i in range(fingers):
            fx = x + (i - (fingers - 1) / 2) * ((w - 4) / max(1, fingers - 1)) * .86
            p.m.quad('cage-spring', [(fx - .55, top, edge), (fx + .55, top, edge), (fx + .55, p.inn(3.6), edge - s * .9),
                                     (fx - .55, p.inn(3.6), edge - s * .9)], Vector((0, 0, -s)))
    if not lite:
        p.m.box('card-slot', (x, p.inn(depth - .3), z - h * .12), (w * .62, .1, 1.1), skip=p.back)
        p.m.box('cage', (x, p.inn(.9), z + h / 2 - t - .15), (w * .5, 1.6, .3), skip=p.back)  # top spring lip
        p.m.box('cage-spring', (x, p.inn(2.2), z - h / 2 + t + .5), (w * .34, 3.6, .5), skip=p.back)  # bail/latch tab
    if populated:
        sx, sz = w - 2 * t - .5, h - 2 * t - .5
        p.m.box('transceiver', (x, p.out(1.4 + .4), z), (sx, 2.2, sz), skip=p.back + (' +x -x +z -z' if lite else ''))
        for sgn in ((-1, 1) if populated == 'lc' else ()):
            bx = x + sgn * min(3.1, w * .24)
            if lite:  # one flat quad per LC bore
                p.m.quad('bore', [(bx - 1.0, p.out(1.8), z - .7), (bx + 1.0, p.out(1.8), z - .7), (bx + 1.0, p.out(1.8), z + 1.3),
                                  (bx - 1.0, p.out(1.8), z + 1.3)], Vector((0, p.side, 0)))
            else:
                p.m.frustum('bore', 'bore', bx, p.out(1.8), z + .3, 1.15, 1.0, .1, p.side, n=8)
        if populated == 'mpo':
            # Closed MPO dust cap: the recessed centre and bright latch keep it
            # legible at rack-view distance without copying vendor geometry.
            p.m.box('rubber', (x, p.out(2.55), z + .2), (min(7.2, sx * .62), .45, min(3.7, sz * .52)), skip=p.back)
            p.m.box('pull-blue', (x, p.out(2.82), z - 2.0), (min(8.0, sx * .70), .35, 1.1), skip=p.back)
        if not lite:
            p.m.box(pull, (x, p.out(2.4), z - sz / 2 - 2.6), (sx * .75, .5, 5.0), skip=p.back)


def qsfp_cage(p, x, z, w=17.2, h=9.0, **kw):
    # Only the 17.2 x 9.0 QSFP/QSFP28 and the callers' QSFP-DD / OSFP openings are authored dims; any other cage size stays this
    # generic frame (UNVERIFIED) rather than an invented per-vendor shape.
    sfp_cage(p, x, z, w, h, quad=True, **kw)


def usb_a(p, x, z, w=13.0, h=7.0, tongue='usb-blue'):
    t = .6
    _opening(p, rect_poly(x, z, w - 2 * t, h - 2 * t), x, z, w, h, 'nickel', .5, 9.0, kind='usb-a')
    p.m.box(tongue, (x, p.inn(5.6), z - .5), (w - 2 * t - 2.2, 6.0, 1.5), skip='+y')
    for sign in (-1, 1):  # shield retention tabs on the frame
        p.m.box('nickel-dark', (x + sign * (w / 2 - t * .5), p.inn(.1) if p.outset <= 0 else p.out(.4), z), (t * .9, .14, 2.2), skip=p.back)


def socket(p, x, z, w, h, ring='nickel-dark', depth=8.0, kind='opening'):
    """Plain shielded rectangular opening (StackWise, StackPower, SD slot, generic proprietary ports)."""
    t = .6
    _opening(p, rect_poly(x, z, w - 2 * t, h - 2 * t), x, z, w, h, ring, .5, depth, kind=kind)


def sc_apc(p, x, z, w=12.6, h=9.6):
    """SC/APC simplex adapter (GPON ONT optical port): shielded square opening with the green APC dust cap seated in it."""
    socket(p, x, z, w, h, depth=9.0, kind='sc-apc')
    p.m.box('pull-green', (x, p.inn(2.6), z), (w - 3.6, 4.6, h - 3.6), skip=p.back)


def dc_jack(p, x, z):
    """Round DC inlet for a barrel plug: plastic housing, bore and centre pin."""
    _opening(p, circle_poly(x, z, 3.3, 16), x, z, 9.4, 9.4, 'jack-plastic', .5, 8.0, kind='inlet')
    p.m.frustum('pin', 'pin', x, p.inn(8.0), z, 1.0, .9, 5.5, p.side, n=8)


def iec_inlet(p, x, z, w=24.0, h=13.0):
    """Fixed-supply IEC C14 inlet: keyed (two lower corners cut, IEC 60320; cut size derived, UNVERIFIED) opening with three pins."""
    p.m.inlets.append((p, 'iec-c14', x, z, {}))
    _opening(p, _key_poly(x, z, w - 1.2, h - 1.2, 2.0), x, z, w, h, 'nickel-dark', .5, 9.0, kind='inlet')
    for dx, dz in ((-6, 2), (6, 2), (0, -2.4)):
        p.m.box('pin', (x + dx, p.inn(6), z + dz), (1.8, 3.5, 1.0), skip=p.back)


def lcm(p, x, z, w=30.0, h=18.0):
    """Small front display: a flush plastic bezel around a recessed black glass (nothing stands past the plate)."""
    p.m.controls.append(('scr', p, x, z, w - 3.0, h - 3.0, None))
    outer, inner = rect_poly(x, z, w, h), rect_poly(x, z, w - 3.0, h - 3.0)
    p.hole(outer)
    top = p.inn(.1)
    p.m.fill('detail', [outer, inner], top, p.side, 'jack-plastic')
    p.m.wall('jack-plastic', outer, p.y, top, inward=False)
    p.m.wall('cavity-wall', inner, top, p.inn(1.2), inward=True)
    p.m.fill('detail', [inner], p.inn(1.2), p.side, 'card-slot')


def usb_c(p, x, z, w=9.6, h=3.9):
    t = .55
    _opening(p, stadium_poly(x, z, w - 2 * t, h - 2 * t), x, z, w, h, 'nickel', .5, 6.5, kind='usb-c')
    p.m.box('usb-black', (x, p.inn(4.2), z), (w - 2 * t - 2.6, 4.4, .5), skip='+y')


def micro_usb(p, x, z, w=7.8, h=3.4):
    poly = [(x - 2.5, z - 1.1), (x + 2.5, z - 1.1), (x + 3.3, z - .3), (x + 3.3, z + 1.1), (x - 3.3, z + 1.1), (x - 3.3, z - .3)]
    _opening(p, poly, x, z, w, h, 'nickel', .5, 5.5, kind='micro-usb')


def rj45_console(p, x, z, w=11.9, h=9.1):
    """Cisco-style console RJ45: light blue surround."""
    rj45(p, x, z, w, h, surround='console-blue')


def reset_pinhole(p, x, z, r=.8):
    p.m.controls.append(('btn', p, x, z, 5.0, 5.0, 'reset'))
    ring = circle_poly(x, z, r * 2.2, 10)
    recessed = p.outset <= 0
    cut = p.hole(ring if recessed else circle_poly(x, z, r, 10))
    hole = circle_poly(x, z, r, 10) if recessed else cut
    top = p.inn(.1) if recessed else p.out(min(.35, p.outset))
    p.m.fill('detail', [ring, hole], top, p.side, 'nickel')
    p.m.wall('nickel', ring, p.y, top, inward=False)
    p.m.wall('cavity-wall', hole, top, p.inn(3.2), inward=True)
    p.m.fill('detail', [hole], p.inn(3.2), p.side, 'cavity')


def fan_tray(p, x, z, w=34.0, h=34.0, r=14.5, blades=7):
    """Hot-swap fan module: raised housing, round opening, seven blades on a hub,
    two grille rings and a cross spoke standing a hair proud of the housing."""
    p.mark('fan')
    outer = rect_poly(x, z, w, h, chamfer=1.2)
    recessed = p.outset <= 0
    top = p.inn(.1) if recessed else p.out(min(.9, p.outset))
    hole = circle_poly(x, z, r, 20)
    p.hole(outer if recessed else hole)
    p.m.fill('detail', [outer, hole], top, p.side, 'psu-body')
    p.m.wall('psu-body', outer, p.y, top, inward=False)
    p.m.wall('cavity-wall', hole, top, p.inn(11), inward=True)
    p.m.fill('detail', [hole], p.inn(11), p.side, 'cavity')
    yb = p.inn(5)
    hub = circle_poly(x, z, 4.6, 12)
    p.m.fill('detail', [hub], p.inn(3.2), p.side, 'fan-hub')
    p.m.wall('fan-hub', hub, p.inn(3.2), yb, inward=False)
    for k in range(blades):
        a0 = 2 * math.pi * k / blades
        pts = [(x + 4.4 * math.cos(a0), yb, z + 4.4 * math.sin(a0)),
               (x + (r - .8) * math.cos(a0 + .12), yb, z + (r - .8) * math.sin(a0 + .12)),
               (x + (r - .8) * math.cos(a0 + .55), yb, z + (r - .8) * math.sin(a0 + .55)),
               (x + 4.4 * math.cos(a0 + .75), yb, z + 4.4 * math.sin(a0 + .75))]
        p.m.quad('fan-blade', pts, Vector((0, p.side, 0)))
    for rr in (r * .42, r * .74):
        ring_o, ring_i = circle_poly(x, z, rr + .35, 20), circle_poly(x, z, rr - .35, 20)
        p.m.fill('detail', [ring_o, ring_i], top, p.side, 'fan-grille')
    for ang in (0, math.pi / 2):
        c, s = math.cos(ang), math.sin(ang)
        grille = p.inn(.05) if recessed else p.out(min(1.2, p.outset))
        p.m.box('fan-grille', (x, grille, z), (abs(c) * 2 * r + abs(s) * .8, .1, abs(s) * 2 * r + abs(c) * .8), skip=p.back)


def psu_module(p, x, z, w, h, proud, inlet=True):
    """Power-supply module: body block, vented end face, IEC C14 inlet with pins,
    two status LEDs and a grab handle. `proud` is how far it stands out of the plate."""
    p.mark('psu')
    end = rect_poly(x, z, w, h)
    p.hole(end)
    allowed = min(proud, p.outset)
    top = p.out(allowed) if allowed else p.inn(.1)
    inner = top - p.side * proud
    p.m.box('psu-body', (x, (top + inner) / 2, z), (w, proud, h), skip=p.ends)
    holes = []
    if inlet:
        p.m.inlets.append((p, 'iec-c14', x + w * .14, z, {}))
        c14 = ccw([(x + w * .14 + a, z + b) for a, b in ((-12, 7.5), (-12, -2.5), (-8.5, -7.5), (8.5, -7.5), (12, -2.5), (12, 7.5))])
        holes.append(c14)
    for i in range(5):
        holes.append(rect_poly(x - w * .30, z + (i - 2) * 3.8, w * .26, 1.5))
    p.m.fill('detail', [end] + holes, top, p.side, 'psu-body')
    for loop in holes:
        p.m.wall('cavity-wall', loop, top, top - p.side * 4.5, inward=True)
        p.m.fill('detail', [loop], top - p.side * 4.5, p.side, 'cavity')
    if inlet:
        for dx, dz in ((-6, 3.2), (6, 3.2), (0, -3.6)):
            p.m.box('pin', (x + w * .14 + dx, top - p.side * 3, z + dz), (1.8, 3, 1.0), skip=p.back)
    for lx, sw in ((x + w * .14 - 6.5, 'led-green'), (x + w * .14 + 6.5, 'led-off')):
        p.m.frustum(sw, sw, lx, top - p.side * .4, z + h * .38, .9, .65, .4, p.side, n=8)
    hx = x + w * .14
    for sgn in (-1, 1):
        p.m.box('psu-handle', (hx + sgn * 12, top - p.side * 2.2, z - h * .38), (2.0, 4.4, 2.2), skip=p.back)
    p.m.box('psu-handle', (hx, top - p.side, z - h * .38), (26, 2.0, 2.4), skip=p.back)


def blank_plate(p, x, z, w, h, proud=3.0, sw='blank-plate'):
    outer = rect_poly(x, z, w, h)
    p.hole(outer)
    allowed = min(proud, p.outset)
    top = p.out(allowed) if allowed else p.inn(.1)
    inner = top - p.side * proud
    p.m.box(sw, (x, (top + inner) / 2, z), (w, proud, h), skip=p.back)
    screw_plane = Plane(p.m, top - p.side * .8, p.side)
    for sgn in (-1, 1):
        screw(screw_plane, x + sgn * (w / 2 - 5), z, r=1.7)


def rack_ear(m, side, y, W, ear_w, H, sw='ear-silver', flange=55.0, thick=3.0):
    """19-inch ear: front plate with two slotted mounting holes, rounded-edge skirt and the
    side flange that bolts to the chassis. `side` = -1 (left) / +1 (right); y is the front plane."""
    x0, x1 = side * W / 2, side * (W / 2 + ear_w)
    outer = rect_poly((x0 + x1) / 2, 0, ear_w, H, chamfer=1.5)
    xc = side * (W / 2 + ear_w * .56)
    slots = [stadium_poly(xc, zc, 9.6, 5.6) for zc in (-H * .30, H * .30)] if H > 30 else [stadium_poly(xc, 0, 9.6, 5.6)]
    m.fill('detail', [outer] + [ccw(s) for s in slots], y, -1, sw)
    m.fill('detail', [outer] + [ccw(s) for s in slots], y + thick, 1, sw)
    m.wall('ear-edge', outer, y, y + thick, inward=False)
    for s in slots:
        m.wall('ear-edge', ccw(s), y, y + thick, inward=True)
    m.box(sw, (side * (W / 2 + .75), y + thick + flange / 2, 0), (1.5, flange, H - 1.0), skip='-y ' + ('+x' if side < 0 else '-x'))


def logo(p, sku):
    """Put the vendor mark on its own `logo` object/material so the app can hide it."""
    if not spec.SKINS[sku['skin']]['logo']:
        return
    _, _, x, z, height = next(item for item in sku['front'] if item[0] == 'logo')
    width = height * spec.SKINS[sku['skin']]['logo_aspect']
    y = p.out(min(.16, p.outset)) if p.outset else p.inn(.1)
    if not p.outset:
        p.hole(rect_poly(x + width / 2, z, width, height))
    # the published model has no mark: a blank plate closes its place
    p.m.fill('face', [rect_poly(x + width / 2, z, width, height)], y - p.side * .05, p.side, p.uv)
    p.m.part = 'logo'
    p.m.face('logo', [(x, y, z - height / 2), (x + width, y, z - height / 2),
                      (x + width, y, z + height / 2), (x, y, z + height / 2)],
             lambda px, py, pz: ((px - x) / width, (pz - z) / height + .5), Vector((0, p.side, 0)))
    p.m.part = None


# ─── power-equipment primitives (UPS / PDU / -48 V plant) ────────────────────
def pit(p, poly, depth, wall_sw='cavity-wall'):
    """Plain recessed pocket: a real hole in the plate, its walls and a back wall (no frame)."""
    hole = p.hole(poly)
    p.m.wall(wall_sw, hole, p.y, p.inn(depth), inward=True)
    p.m.fill('detail', [hole], p.inn(depth), p.side, 'cavity')
    return hole


def _blade(p, x, z, w, h, depth, sw='pin'):
    """Contact blade standing on the back wall of a pocket `depth` deep (inner face skipped, so nothing is coplanar)."""
    p.m.box(sw, (x, p.inn(depth - 1.4), z), (w, 2.8, h), skip=p.back)


def _key_poly(x, z, w, h, k):
    """Rectangle with the two lower corners cut: the IEC 60320 keying."""
    a, b = w / 2, h / 2
    return [(x - a, z + b), (x + a, z + b), (x + a, z - b + k), (x + a - k, z - b), (x - a + k, z - b), (x - a, z - b + k)]


def iec_outlet(p, x, z, kind='c13', lock=False):
    """Female C13 (UPS/PDU) or C19/Cx outlet: keyed pocket with line, neutral and earth blades."""
    p.mark('outlet')
    w, h, k, sp = {'c13': (21.5, 15.5, 3.4, 6.2), 'c19': (29.8, 21.0, 4.6, 8.8)}[kind]
    pit(p, _key_poly(x, z, w, h, k), 9.0)
    for sgn in (-1, 1):
        _blade(p, x + sgn * sp, z + h * .12, 1.6, h * .36, 9.0)
    _blade(p, x, z - h * .24, w * .30, 1.5, 9.0)
    if lock:  # U-lock style retention tab above the pocket
        p.m.box('drive-latch', (x, p.inn(1.6), z + h / 2 - 1.4), (w * .36, 1.4, 1.2), skip=p.back)


def nema_outlet(p, x, z, kind='5-20'):
    """NEMA 5-15R / 5-20R (rounded-rectangle receptacle; only the 20 A one has the T-slot) or L5-30R (round locking receptacle)."""
    p.mark('outlet')
    if kind in ('5-20', '5-15'):
        pit(p, rect_poly(x, z, 27.0 if kind == '5-20' else 24.0, 22.0, chamfer=3.0), 11.0)
        _blade(p, x - 6.5, z + 3.0, 2.4, 7.5, 11.0)
        _blade(p, x + 6.5, z + 3.0, 2.4, 7.5, 11.0)
        if kind == '5-20':
            _blade(p, x + 6.5, z + 6.4, 7.4, 2.2, 11.0)  # the T of the neutral slot
        p.m.frustum('pin', 'pin', x, p.inn(11.0), z - 5.6, 2.3, 2.0, 2.8, p.side, n=10)
    else:
        pit(p, circle_poly(x, z, 19.5, 28), 12.0)
        for ang in (90, 210, 330):
            cx, cz = x + 10 * math.cos(math.radians(ang)), z + 10 * math.sin(math.radians(ang))
            p.m.frustum('pin', 'pin', cx, p.inn(12.0), cz, 2.4, 2.1, 3.0, p.side, n=10)


def iec_c20_inlet(p, x, z, w=33.0, h=18.0):
    """Fixed C20 appliance inlet: shielded opening, two vertical blades and the wide earth blade."""
    p.m.inlets.append((p, 'iec-c20', x, z, {}))
    socket(p, x, z, w, h, depth=10.0, kind='inlet')
    for dx in (-9.0, 9.0):
        _blade(p, x + dx, z + 2.4, 2.4, 6.6, 10.0)
    _blade(p, x, z - 3.6, 7.0, 2.4, 10.0)


def breaker(p, x, z, w=14.0, h=22.0, live=False):
    """Toggle breaker: black moulded housing, a slot along its long side and a small lever thrown to the ON end, green mark.
    `live`: the app puts a handle there that can be thrown (mcb-lever)."""
    p.mark('breaker')
    pit(p, rect_poly(x, z, w, h, chamfer=1.0), 8.0)
    p.m.box('psu-body', (x, p.inn(3.95), z), (w - 1.0, 7.8, h - 1.0), skip=p.back)
    flat = w > h                                     # lever travels sideways on a wide breaker, up/down on a tall one
    run, wide = (w if flat else h) * .62, min(5.0, (h if flat else w) * .42)
    slot = (run, .10, wide) if flat else (wide, .10, run)
    p.m.box('cavity-wall', (x, p.inn(.0), z), slot, skip=p.back)
    on = run * .24
    lever = (run * .30, .8, wide * .82) if flat else (wide * .82, .8, run * .30)
    cx, cz = (x + on, z) if flat else (x, z + on)
    if not live:
        p.m.box('psu-label', (cx, p.inn(.02), cz), lever, skip=p.back)
    mark = (.9, .10, wide * .7) if flat else (wide * .7, .10, .9)
    p.m.box('led-green', (x - run * .34, p.inn(-.06), z) if flat else (x, p.inn(-.06), z - run * .34), mark, skip=p.back)


def terminal_block(p, x, z, w, h, n, depth=12.0):
    """Hard-wire terminal compartment: recessed pocket, bus bar and `n` slotted clamp screws."""
    p.mark('terminal')
    pit(p, rect_poly(x, z, w, h, chamfer=.8), depth)
    p.m.box('nickel-dark', (x, p.inn(depth - 2.0), z), (w - 3.0, 4.0, h * .42), skip=p.back)
    pitch = (w - 9.0) / max(1, n - 1) if n > 1 else 0
    p.m.inlets.append((p, 'dc-terminal', x, z, {'screws': n, 'pitch_mm': round(pitch, 1), 'recess_mm': round(depth - 5.8, 1)}))
    for i in range(n):
        cx = x + (i - (n - 1) / 2) * pitch
        p.m.frustum('screw', 'screw', cx, p.inn(depth - 4.0), z, min(3.4, h * .20), min(3.0, h * .18), 1.8, p.side, n=10)
        p.m.box('screw-slot', (cx, p.inn(depth - 5.9), z), (min(4.6, h * .26), .1, .5), skip=p.back)


def stud_pairs(p, x, z):
    """Shelf feed for two-hole lugs: a compartment with two M6 studs, 15.875 mm apart, for each of the two poles."""
    p.mark('terminal')
    pit(p, rect_poly(x, z, 50.0, 34.0, chamfer=1.2), 14.0)
    p.m.inlets.append((p, 'dc-studs', x, z, {'pitch_mm': 24.0, 'recess_mm': 12.0}))
    for cx in (x - 12.0, x + 12.0):
        p.m.box('nickel-dark', (cx, p.inn(13.0), z), (16.0, 2.0, 27.0), skip=p.back)
        for cz in (z - 7.94, z + 7.94):
            p.m.frustum('nickel', 'nickel', cx, p.inn(12.0), cz, 2.9, 2.8, 9.0, p.side, n=12)
    p.m.box('jack-plastic', (x, p.inn(8.0), z), (1.6, 12.0, 32.0), skip=p.back)


def dc_plug_inlet(p, x, z):
    """Two-pole socket of a pluggable -48 V feed, as wide as the cable plug that goes into it (plug-dc-inline)."""
    p.m.inlets.append((p, 'dc-plug', x, z, {}))
    p.mark('terminal')
    socket(p, x, z, 25.0, 13.4, ring='jack-plastic', depth=8.0)
    for dx in (-6.5, 6.5):
        p.m.box('pin', (x + dx, p.inn(5.5), z), (2.2, 4.0, 5.0), skip=p.back)


def cord_boot(p, x, z, r=9.0, depth=20.0):
    """Fixed power-cord gland inside the envelope: collar pocket with the rubber cable root rising to the panel."""
    p.mark('cord')
    pit(p, circle_poly(x, z, r + 2.2, 22), depth - 2.0)
    p.m.frustum('rubber', 'rubber', x, p.inn(depth - 2.0), z, r, r * .78, depth - 2.8, p.side, n=18)


def ground_stud(p, x, z):
    """Protective-earth stud: hex nut and threaded post in a shallow well, inside the envelope."""
    p.mark('ground')
    pit(p, circle_poly(x, z, 6.0, 20), 4.0)
    p.m.frustum('nickel', 'nickel', x, p.inn(4.0), z, 4.6, 4.6, 2.0, p.side, n=6)
    p.m.frustum('contact-gold', 'contact-gold', x, p.inn(2.0), z, 2.2, 2.0, 1.9, p.side, n=12)


def case_screws(p, W, H):
    """The four cover screws of a sheet-metal rear, left out where something else is drawn."""
    at = [(sx * (W / 2 - 6), sz * (H / 2 - 6)) for sx in (-1, 1) for sz in (-1, 1)]
    at = [(x, z) for x, z in at if clear(p, x, z, 2.2, 2.2)]
    for x, z in at:
        screw(p, x, z, r=1.5)
    if at:
        p.mark('screws')


def clear(p, x, z, a, b):
    """Is the rectangle of half sides a, b around (x, z) free of openings."""
    return not any(min(u for u, _ in h) < x + a and max(u for u, _ in h) > x - a and min(v for _, v in h) < z + b and max(v for _, v in h) > z - b for h in p.holes)


def vent_field(p, x0, z0, x1, z1, pitch, d, kind, keep=()):
    """Perforation cut into the plate, on the same staggered grid as the painted one (`Plate.vents`). It leaves out the openings that are
    already there and the outlines in `keep`; at most 500 holes a field, so a large one gets a coarser grid."""
    share = .87 if kind == 'hex' else 3.4
    while (x1 - x0) * (z1 - z0) / (pitch * pitch * share) > 500:
        pitch, d = pitch * 1.15, d * 1.15
    a, b = (d / 2, d / 2) if kind == 'hex' else (d * 1.4, d * .28)
    step, cut, taken = pitch * (1 if kind == 'hex' else 3.4), [], [*p.holes, *keep]
    for row in range(int((z1 - z0) / (pitch * (.87 if kind == 'hex' else 1)))):
        z = z0 + pitch / 2 + row * pitch * (.87 if kind == 'hex' else 1)
        x = x0 + a + (step / 2 if row % 2 else 0)
        while x + a <= x1:
            if not any(min(u for u, _ in h) < x + a + .6 and max(u for u, _ in h) > x - a - .6 and min(v for _, v in h) < z + b + .6
                       and max(v for _, v in h) > z - b - .6 for h in taken):
                cut.append([(x + a * math.cos(math.pi / 3 * k), z + a * math.sin(math.pi / 3 * k)) for k in range(6)] if kind == 'hex' else rect_poly(x, z, 2 * a, 2 * b))
            x += step
    for poly in cut:
        pit(p, poly, 5.0)
    if cut:
        p.mark('vent')


def vent_slots(p, x, z, w, h, n, depth=6.0):
    """`n` horizontal intake slots filling a w x h area."""
    p.mark('vent')
    pitch = h / n
    for i in range(n):
        pit(p, rect_poly(x, z + h / 2 - pitch * (i + .5), w, pitch * .45, chamfer=.3), depth)


def vent_hex(p, x, z, w, h, r=2.0, depth=5.0):
    """Hexagonal perforation filling a w x h area (flat-top hexes, r = circumradius, 12% web)."""
    p.mark('vent')
    dx, dz = 1.5 * r * 1.12, math.sqrt(3) * r * 1.12
    cols, rows = int(w // dx), int(h // dz)
    for i in range(cols):
        for j in range(rows):
            cx = x - (cols - 1) * dx / 2 + i * dx
            cz = z - (rows - 1) * dz / 2 + j * dz + (dz / 4 if i % 2 else -dz / 4)
            if abs(cz - z) <= h / 2 - r * .87:
                pit(p, [(cx + r * math.cos(math.pi / 3 * k), cz + r * math.sin(math.pi / 3 * k)) for k in range(6)], depth)


def vent_zigzag(p, x0, x1, za, zb, n, thick=1.3, depth=2.0):
    """Chevron band: n teeth between x0..x1, rising from za to zb and back (thick = vertical stroke width)."""
    p.mark('vent')
    for i in range(n):
        xa, xb = x0 + i * (x1 - x0) / n, x0 + (i + 1) * (x1 - x0) / n
        pit(p, [(xa, za), ((xa + xb) / 2, zb), (xb, za), (xb, za - thick), ((xa + xb) / 2, zb - thick), (xa, za - thick)], depth)


def vent_geo(p, items):
    """Apply a spec `vent_geo` list: ('slot', x, z, w, h, n) | ('hex', x, z, w, h, r) | ('zigzag', x0, x1, za, zb, n)."""
    for kind, *a in items:
        {'slot': vent_slots, 'hex': vent_hex, 'zigzag': vent_zigzag}[kind](p, *a)


# ─── materials ───────────────────────────────────────────────────────────────
def _srgb_to_linear(c):
    c /= 255
    return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4


def _image(name, path, colorspace='sRGB'):
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    img.pack()
    img.name = name
    return img


def _tex(nodes, img, location, interp='Linear'):
    node = nodes.new('ShaderNodeTexImage')
    node.image, node.interpolation, node.location = img, interp, location
    return node


def make_materials(prefix, skin_name):
    """PBR materials: face atlas, powder-coat shell, palette details and togglable logo."""
    skin = spec.SKINS[skin_name]
    mats = {}

    def new(name):
        mat = bpy.data.materials.new(f'{prefix}-{name}')
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes['Principled BSDF']
        return mat, bsdf, mat.node_tree

    mat, bsdf, tree = new('face')
    mat.diffuse_color = (*(_srgb_to_linear(c) for c in skin['face']), 1)
    tex = _tex(tree.nodes, _image(f'{prefix}-face', os.path.join(TEX_DIR, f'{prefix}-face.png')), (-400, 200))
    tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value, bsdf.inputs['Metallic'].default_value = skin['face_rough'], skin['face_metal']
    mats['face'] = mat

    mat, bsdf, tree = new('steel')
    mat.diffuse_color = (*(_srgb_to_linear(c) for c in skin['shell']), 1)
    bsdf.inputs['Base Color'].default_value = (*(_srgb_to_linear(c) for c in skin['shell']), 1)
    bsdf.inputs['Roughness'].default_value, bsdf.inputs['Metallic'].default_value = skin['shell_rough'], skin['shell_metal']
    mats['shell'] = mat

    mat, bsdf, tree = new('detail')
    mat.diffuse_color = (.18, .2, .22, 1)
    color = _tex(tree.nodes, _image('palette-color', os.path.join(TEX_DIR, 'palette-color.png')), (-700, 300), 'Closest')
    orm = _tex(tree.nodes, _image('palette-orm', os.path.join(TEX_DIR, 'palette-orm.png'), 'Non-Color'), (-700, 0), 'Closest')
    emit = _tex(tree.nodes, _image('palette-emit', os.path.join(TEX_DIR, 'palette-emit.png')), (-700, -300), 'Closest')
    split = tree.nodes.new('ShaderNodeSeparateColor')
    split.location = (-400, 0)
    tree.links.new(orm.outputs['Color'], split.inputs['Color'])
    tree.links.new(color.outputs['Color'], bsdf.inputs['Base Color'])
    tree.links.new(split.outputs['Green'], bsdf.inputs['Roughness'])
    tree.links.new(split.outputs['Blue'], bsdf.inputs['Metallic'])
    tree.links.new(emit.outputs['Color'], bsdf.inputs['Emission Color'])
    bsdf.inputs['Emission Strength'].default_value = 1.0
    mats['detail'] = mat
    if not skin['logo']:
        return mats

    mat, bsdf, tree = new('logo')
    mat.name = 'logo'
    mat.diffuse_color = (*(_srgb_to_linear(c) for c in skin['accent']), 1)
    tex = _tex(tree.nodes, _image(f'{prefix}-logo', os.path.join(TEX_DIR, f'{prefix}-logo.png')), (-400, 200))
    tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    tree.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
    bsdf.inputs['Roughness'].default_value = .45
    mats['logo'] = mat
    return mats


def export(objs, path):
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=path, use_selection=True, export_format='GLB', export_apply=True,
                              export_yup=True, export_image_format='AUTO', export_extras=True, export_attributes=True,
                              export_meshopt_compression_enable=True)
    print('wrote', path, os.path.getsize(path), 'bytes')
    release()


def release():
    """Reset to an empty scene: drop every datablock (incl. the packed texture images), purge orphans, collect garbage.

    Called after each export (and after a failed build) so a Blender process can build up to 4 keys
    back to back with memory returning to baseline; output is identical to a one-key process."""
    for name in ('objects', 'collections', 'meshes', 'materials', 'node_groups', 'textures', 'images', 'cameras', 'lights',
                 'curves', 'worlds'):
        coll = getattr(bpy.data, name)
        for block in list(coll):
            coll.remove(block)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    gc.collect()


def rss_mb():
    """Current resident set of this process in MB (Linux /proc; 0 elsewhere)."""
    try:
        with open('/proc/self/statm') as f:
            return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') // 2**20
    except (OSError, ValueError, AttributeError):
        return 0


def isolated(key, build, *args, **kw):
    """Build one key; a failure is printed and returned (False) instead of killing the other keys in this process."""
    try:
        build(*args, **kw)
        return True
    except Exception:  # noqa: BLE001 - one broken SKU must not hide the rest of the group
        traceback.print_exc()
        print('FAILED', key, flush=True)
        return False
    finally:
        release()
        print(f'[mem] {key}: rss {rss_mb()} MB after reset', flush=True)
