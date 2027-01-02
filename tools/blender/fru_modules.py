"""Field-replaceable supplies, fan trays, PCIe cards and bay covers that had no model of their own.

One builder per kind, driven by the table below. Face at Y = 0, the module goes into its bay towards -Y; handles, latches and
screw heads stand out towards +Y, as on the real parts. Sizes are the bay openings of the host's chassis model (bays.json) unless
the vendor publishes the module's own. What the vendors do not publish - the exact place of inlet, lamps and latch, and the
depth - is authored and therefore UNVERIFIED; `note` in FRUS says so per part.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import bpy  # noqa: E402
import fidelity as fx  # noqa: E402
import fidelity_spec as spec  # noqa: E402

BAYS = json.load(open(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'frontend', 'src', 'lib', 'three', 'bays.json'), encoding='utf-8'))
BLUE, RED, ORANGE = 'pull-blue', 'tab-red', 'pull-orange'  # airflow marks: Cisco port-side exhaust blue / intake burgundy, Juniper AFO orange / AFI blue


def _text(entries, name, rgb=(.80, .81, .79, 1)):
    """Small service print on the face (built-in font, no vendor artwork)."""
    ink = bpy.data.materials.new(name)
    ink.diffuse_color = rgb
    ink.use_nodes = True
    ink.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = rgb
    out = []
    for text, x, z, size in entries:
        bpy.ops.object.text_add(location=(x * .001, .00012, z * .001), rotation=(math.pi / 2, 0, math.pi))
        obj = bpy.context.object
        obj.data.body, obj.data.align_x, obj.data.align_y = text, 'CENTER', 'CENTER'
        obj.data.size = size * .001
        obj.data.resolution_u = 2
        bpy.ops.object.convert(target='MESH')
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        obj.data.materials.append(ink)
        out.append(obj)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in out:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = out[0]
    if len(out) > 1:
        bpy.ops.object.join()
    out[0].name = name
    return out[0]


def _start(label, w, h, d, skin):
    m = fx.Model(f'fru-{label.lower()}', spec.c9300())
    shell, face_sw = ('nickel-dark', 'nickel') if skin == 'steel' else ('psu-body', 'psu-body')
    m.box(shell, (0, -d / 2 - .2, 0), (w - .6, d - .4, h - .6), skip='+y')
    for y in (-d * .3, -d * .62):  # folded seams of the sheet-metal case
        m.box('nickel-dark', (0, y, h / 2 - .2), (w - 6, 1.0, .5), skip='-z')
    return m, fx.Panel(m, -.2, 1, spec.swatch_uv(face_sw), w - .4, h - .4, skirt=1.4, chamfer=.6)


def _handle(m, x0, x1, z, reach=15.0, bar=4.2, sw='psu-handle', upright=False):
    """Pull handle: two feet and a bar, across (x0..x1 at z) or upright (z is then the pair of ends, x0 the place)."""
    if upright:
        lo, hi = z
        for end in (lo + bar / 2, hi - bar / 2):
            m.box(sw, (x0, reach / 2, end), (bar, reach, bar), skip='-y')
        m.box(sw, (x0, reach - bar / 2, (lo + hi) / 2), (bar, bar, hi - lo - 2 * bar + .02), skip='+z -z')
        return
    for x in (x0 + bar / 2, x1 - bar / 2):
        m.box(sw, (x, reach / 2, z), (bar, reach, bar), skip='-y')
    m.box(sw, ((x0 + x1) / 2, reach - bar / 2, z), (x1 - x0 - 2 * bar + .02, bar, bar), skip='+x -x')


def _latch(m, x, z, tall, sw, reach=9.0):
    """Release lever beside the inlet: a bent tab with a ribbed thumb rest in the airflow colour."""
    m.box(sw, (x, reach / 2, z), (2.0, reach, tall), skip='-y')
    m.box(sw, (x - 1.6, reach - .9, z), (5.2, 1.8, tall))
    for k in range(3):
        m.box(sw, (x - 1.6, reach + .25, z + (k - 1) * tall * .24), (4.0, .5, 1.1), skip='-y')


def _inlet(p, m, kind, x, z):
    if kind == 'c14':
        fx.iec_inlet(p, x, z, w=27.0, h=19.5 if p.H > 26 else 16.0)
    elif kind == 'c20':
        fx.iec_c20_inlet(p, x, z, w=32.0, h=min(22.0, p.H - 8))
    elif kind == 'safd':  # Saf-D-Grid style high-voltage inlet: rounded pocket with three blades
        fx.socket(p, x, z, 27.0, min(18.0, p.H - 8), depth=10.0)
        for dx in (-7.5, 0, 7.5):
            fx._blade(p, x + dx, z, 2.2, 8.0, 10.0)
    else:  # dc: guarded clamp block, two poles or three
        fx.terminal_block(p, x, z, 30.0, min(17.0, p.H - 10), 3 if kind == 'dc3' else 2, depth=9.0)
        m.box('psu-handle', (x, 1.6, z + min(17.0, p.H - 10) / 2 + 1.6), (31.0, 3.2, 1.4), skip='-y')  # hinged guard, open


def psu(out, label, w, h, d, inlet='c14', tab=BLUE, skin='steel', watts=None):
    m, face = _start(label, w, h, d, skin)
    half = w / 2
    big = inlet in ('c20', 'dc', 'dc3')                        # None: its cable goes to the tray the supply slides into
    ix = half - (24.0 if big else 21.5)                       # inlet towards +x, latch outside it
    gx0, gx1 = -half + 3.0, ix - (17.5 if big else 15.5) if inlet else half - 9.0  # the rest is air
    gw, gh = gx1 - gx0, h - 9.0
    if inlet:
        _inlet(face, m, inlet, ix, -1.0 if h < 45 else -h * .12)
    r = 1.75 if gw < 45 else 2.2
    fx.vent_hex(face, (gx0 + gx1) / 2, 0, gw, gh, r=r, depth=6.0)
    if gw > 22:
        _handle(m, gx0 + 1.0, gx1 - 1.0, -h * .22 if h < 45 else 0, reach=14.0)
    else:
        _handle(m, gx0 + 3.0, 0, (-h / 2 + 4, h / 2 - 4), reach=14.0, upright=True)
    _latch(m, half - 3.2, -1.0, min(16.0, h * .42), tab)
    for k, sw in enumerate(('led-green', 'led-off' if (inlet or 'dc').startswith('dc') else 'led-green')):
        fx.led(face, ix - 5.0 + k * 10.0, h / 2 - 3.6, sw, r=1.0, proud=.35)
    for x in (-22.0, -7.0, 8.0, 23.0):                        # blind-mate contacts at the far end
        if abs(x) < half - 8:
            m.box('contact-gold', (x, -d + .3, -h * .18), (9.0, 1.2, 7.0), skip='+y')
    m.box('sticker', (0, -d * .45, h / 2 - .15), (w * .55, d * .30, .2), skip='-z')
    face.build()
    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    ink = (.08, .08, .09, 1) if skin == 'steel' else (.80, .81, .79, 1)
    words = [(label, (gx0 + gx1) / 2, h / 2 - 3.0, 2.5)]
    if watts:
        words.append((f'{watts} W', (gx0 + gx1) / 2, -h / 2 + 2.6, 2.3))
    objs.append(_text(words, f'fru-print-{label.lower()}', ink))
    fx.export(objs, out)


def fan(out, label, w, h, d, n=1, tab=BLUE, skin='steel', rows=1):
    m, face = _start(label, w, h, d, skin)
    side = 9.0 if w > 50 else 0.0                              # room for the latch and the lamp beside the fans
    cell = (w - 2 * side - 2.0) / n
    r = min(cell / 2 - 1.2, (h / rows) / 2 - (2.0 if h < 45 else 5.0))
    for i in range(n):
        for j in range(rows):
            x, z = (i - (n - 1) / 2) * cell, (j - (rows - 1) / 2) * h / rows
            hole = fx.circle_poly(x, z, r, 28)
            face.hole(hole)
            m.wall('cavity-wall', hole, face.y, face.inn(16), inward=True)
            m.fill('detail', [hole], face.inn(16), 1, 'cavity')
            m.frustum('fan-hub', 'fan-hub', x, face.inn(9.0), z, r * .36, r * .33, 5.0, 1, n=18)
            blades = 9 if r > 20 else 7
            for k in range(blades):                            # pitched blades: the leading edge stands nearer to the grille
                a = 2 * math.pi * k / blades
                p0, p1, q0, q1 = a, a + .80, a + .16, a + .74
                pts = [(x + r * .34 * math.cos(p0), face.inn(4.6), z + r * .34 * math.sin(p0)),
                       (x + r * .95 * math.cos(q0), face.inn(4.0), z + r * .95 * math.sin(q0)),
                       (x + r * .95 * math.cos(q1), face.inn(8.6), z + r * .95 * math.sin(q1)),
                       (x + r * .34 * math.cos(p1), face.inn(7.6), z + r * .34 * math.sin(p1))]
                m.quad('fan-blade', pts, (fx.Vector((0, 1, 0))))
            for rr in (r * .30, r * .55, r * .80):             # finger guard: rings of wire on four spokes
                ring_o, ring_i = fx.circle_poly(x, z, rr + .45, 24), fx.circle_poly(x, z, rr - .45, 24)
                m.fill('detail', [ring_o, ring_i], .6, 1, 'nickel')
                m.wall('nickel', ring_o, .0, .6, inward=False)
            for ang in (0, math.pi / 2):
                c, s = abs(math.cos(ang)), abs(math.sin(ang))
                m.box('nickel', (x, .1, z), (c * 2 * r + s * .9, .8, s * 2 * r + c * .9), skip='-y')
            if r > 9:
                for sx in (-1, 1):
                    for sz in (-1, 1):
                        if abs(x + sx * r * .92) < w / 2 - 1.4 and abs(z + sz * r * .92) < h / 2 - 1.4:
                            fx.screw(face, x + sx * r * .92, z + sz * r * .92, r=1.1, proud=.4)
    if side:
        for sx in (-1, 1):
            _latch(m, sx * (w / 2 - 3.6) + (0 if sx > 0 else 1.6), 0, min(22.0, h * .5), tab)
        fx.led(face, w / 2 - 5.0, h / 2 - 4.0, 'led-green', r=1.0, proud=.35)
    else:                                                      # a single narrow fan is pulled by a tab across its foot
        m.box(tab, (0, 5.0, -h / 2 + 2.0), (w * .52, 10.0, 1.6), skip='-y')
        m.box(tab, (0, 9.4, -h / 2 + 3.4), (w * .52, 1.4, 4.2))
        fx.led(face, w / 2 - 3.0, h / 2 - 3.0, 'led-green', r=.8, proud=.3)
    m.box('contact-gold', (0, -d + .3, 0), (min(18.0, w * .4), 1.2, 6.0), skip='+y')
    face.build()
    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    if side:
        objs.append(_text([(label, 0, h / 2 - 2.2, 2.2)], f'fru-print-{label.lower()}', (.08, .08, .09, 1) if skin == 'steel' else (.80, .81, .79, 1)))
    fx.export(objs, out)


def card(out, label, w, h, d, cages=()):
    """Low-profile PCIe card: bracket at Y = 0 with its cages, green board and heat sink behind it. Drawn standing (h along Z)."""
    m = fx.Model(f'fru-{label.lower()}', spec.c9300())
    face = fx.Panel(m, 0, 1, spec.swatch_uv('nickel'), w, h, skirt=1.0, chamfer=.4)
    pitch = h * .8 / max(1, len(cages))
    for i, kind in enumerate(cages):
        z = (len(cages) - 1) / 2 * pitch - i * pitch
        if kind == 'rj45':
            fx.rj45(face, 0, z, w=min(11.9, w - 3), h=9.1, leds=('led-green', 'led-off'))
        else:
            fx.socket(face, 0, z, min(w - 3.0, 9.4), 13.8 if kind == 'sfp' else 18.6, depth=12.0)
    for z in (-h / 2 + 4.0, h / 2 - 4.0):
        fx.screw(face, 0, z, r=1.1, proud=.3)
    m.box('pcb-green', (-w * .28, -d / 2, 0), (1.6, d - 2, h - 6))
    m.box('nickel-dark', (w * .02, -d * .52, 0), (w * .5, d * .38, h * .55))
    for k in range(7):
        m.box('nickel', (w * .30, -d * .52 + (k - 3) * d * .05, 0), (w * .12, 1.2, h * .52))
    m.box('contact-gold', (-w * .28, -d * .6, -h / 2 + 1.0), (1.2, d * .4, 4.0))
    face.build()
    fx.export(m.finish(fx.make_materials('c9300', 'cisco')), out)


def cover(out, w, h):
    """Bay cover: a plate that overlaps the opening by 1 mm, a pressed rim, two captive screws and a finger lip on the wider ones."""
    m = fx.Model('fru-cover', spec.c9300())
    W, H = w + 2.0, h + (1.0 if h < 45 else 2.0)
    m.box('blank-plate', (0, .5, 0), (W, 1.0, H), skip='-y')
    rim = 1.0
    for x, z, sx, sz in ((0, H / 2 - 2.2, W - 4.4, rim), (0, -H / 2 + 2.2, W - 4.4, rim), (-W / 2 + 2.2, 0, rim, H - 3.4), (W / 2 - 2.2, 0, rim, H - 3.4)):
        m.box('drive-caddy', (x, 1.2, z), (sx, .4, sz), skip='-y')
    face = fx.Plane(m, 1.0, 1)
    along = w >= h
    for s in (-1, 1):
        fx.screw(face, s * (w / 2 - 6.0) if along else 0, 0 if along else s * (h / 2 - 6.0), r=min(2.6, min(w, h) * .13), proud=1.4)
    if min(w, h) > 26:
        m.box('drive-caddy', (0, 3.0, -h * .12), (min(26.0, w * .4), 4.0, 1.4), skip='-y')
    fx.export(m.finish(fx.make_materials('c9300', 'cisco')), out)


UNPUBLISHED = 'face layout and depth authored, UNVERIFIED'
FRUS = {
    'c9k-pwr-1600wac-r': (psu, dict(label='C9K-PWR-1600WAC-R', w=76.0, h=34.0, d=270, inlet='c14', watts=1600)),
    'c9k-pwr-1600wdc-r': (psu, dict(label='C9K-PWR-1600WDC-R', w=76.0, h=34.0, d=270, inlet='dc', watts=1600)),
    'c9k-t2-fantray': (fan, dict(label='C9K-T2-FANTRAY', w=170.0, h=34.0, d=95, n=5)),
    'nxa-pac-650w-pe': (psu, dict(label='NXA-PAC-650W-PE', w=68.0, h=34.0, d=250, tab=BLUE, watts=650)),
    'nxa-pac-650w-pi': (psu, dict(label='NXA-PAC-650W-PI', w=68.0, h=34.0, d=250, tab=RED, watts=650)),
    'nxa-fan-35cfm-pe': (fan, dict(label='NXA-FAN-35CFM-PE', w=36.0, h=34.0, d=110, tab=BLUE)),
    'nxa-fan-35cfm-pi': (fan, dict(label='NXA-FAN-35CFM-PI', w=36.0, h=34.0, d=110, tab=RED)),
    'nxa-pac-3200w-pi': (psu, dict(label='NXA-PAC-3200W-PI', w=87.0, h=41.0, d=330, inlet='c20', tab=RED, watts=3200)),
    'nxasfan-160cfm2pi': (fan, dict(label='NXASFAN-160CFM2PI', w=81.0, h=80.0, d=120, tab=RED)),
    'dgx-h100-psu-3300w': (psu, dict(label='DGX H100 PSU', w=70.0, h=43.6, d=320, inlet='c20', tab='pull-green', watts=3300)),
    'jpsu-650w-ac-ai': (psu, dict(label='JPSU-650W-AC-AI', w=68.0, h=34.0, d=230, tab=BLUE, watts=650)),
    'jpsu-650w-dc-afi': (psu, dict(label='JPSU-650W-DC-AFI', w=68.0, h=34.0, d=230, inlet='dc', tab=BLUE, watts=650)),
    'qfx5110-fanafo': (fan, dict(label='QFX5110-FANAFO', w=40.0, h=34.0, d=110, tab=ORANGE)),
    'qfx5110-fanafi': (fan, dict(label='QFX5110-FANAFI', w=40.0, h=34.0, d=110, tab=BLUE)),
    'pwr-3kw-ac-v2': (psu, dict(label='PWR-3KW-AC-V2', w=100.0, h=30.0, d=380, inlet=None, watts=3000)),
    'pwr-2kw-dc-v2': (psu, dict(label='PWR-2KW-DC-V2', w=100.0, h=30.0, d=380, inlet=None, watts=2100)),
    'asr-9006-fan': (fan, dict(label='ASR-9006-FAN', w=130.0, h=82.0, d=300, n=2, skin='black')),
    'asr-9006-fan-v2': (fan, dict(label='ASR-9006-FAN-V2', w=130.0, h=82.0, d=300, n=2, skin='black')),
    'pwr-c1-1900whv-t': (psu, dict(label='PWR-C1-1900WHV-T', w=82.5, h=40.1, d=348, inlet='safd', skin='black', watts=1900)),
    'nmpsu_ac': (psu, dict(label='nMPSU AC', w=68.0, h=34.0, d=220, skin='black', watts=800)),
    'nmpsu_dc': (psu, dict(label='nMPSU DC', w=68.0, h=34.0, d=220, inlet='dc', skin='black', watts=700)),
    'pdx701': (psu, dict(label='PDX701', w=110.0, h=100.0, d=200, inlet='dc3', skin='steel')),
    'fx701': (fan, dict(label='FX701', w=170.0, h=100.0, d=180, n=2, skin='steel')),
    '9900-sacpwa': (psu, dict(label='9900-SACPWA', w=90.0, h=60.0, d=300, inlet='c20', skin='black')),
    '9900-sdcpwa': (psu, dict(label='9900-SDCPWA', w=90.0, h=60.0, d=300, inlet='dc3', skin='black')),
    '9900-sfana': (fan, dict(label='9900-SFANA', w=110.0, h=120.0, d=200, n=1, skin='black')),
    '5960-pwr-ac70': (psu, dict(label='5960-PWR-AC70', w=68.0, h=34.0, d=230, skin='black')),
    '5960-pwr-dc40': (psu, dict(label='5960-PWR-DC40', w=68.0, h=34.0, d=230, inlet='dc', skin='black')),
    '5960-pwr-dc80': (psu, dict(label='5960-PWR-DC80', w=70.0, h=60.0, d=230, inlet='dc', skin='black')),
    '5960h-fan': (fan, dict(label='5960H-FAN', w=38.0, h=34.0, d=110)),
    '5960m-fan': (fan, dict(label='5960M-FAN', w=52.0, h=60.0, d=120)),
    '4xc7a08238': (card, dict(label='4XC7A08238', w=18.0, h=79.0, d=167, cages=('qsfp', 'qsfp'))),
    '4xc7a62580': (card, dict(label='4XC7A62580', w=18.0, h=79.0, d=140, cages=('sfp', 'sfp'))),
    '4xc7a81883': (card, dict(label='4XC7A81883', w=18.0, h=79.0, d=150, cages=('sfp', 'sfp', 'sfp', 'sfp'))),
}
COVERS = sorted({tuple(v[2:] if len(v) > 2 else v) for bays in BAYS.values() for slot, v in bays.items() if not slot.startswith('_')})


def cover_name(w, h):
    return f'blank-{round(w * 10)}x{round(h * 10)}'


def builders(out_dir):
    """name -> zero-argument build, for run_blender."""
    out = {key: (lambda key=key, f=f, a=a: f(os.path.join(out_dir, f'{key}.glb'), **a)) for key, (f, a) in FRUS.items()}
    os.makedirs(os.path.join(out_dir, 'covers'), exist_ok=True)
    out.update({cover_name(w, h): (lambda w=w, h=h: cover(os.path.join(out_dir, 'covers', f'{cover_name(w, h)}.glb'), w, h)) for w, h in COVERS})
    return out


if __name__ == '__main__':
    only = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    target = os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'frontend', 'public', '3d', 'modules')
    todo = {k: b for k, b in builders(target).items() if not only or k in only or (k.startswith('blank-') and 'covers' in only)}
    bad = [k for k, b in todo.items() if not fx.isolated(k, b)]
    print('FRU built', len(todo) - len(bad), 'failed', bad)
