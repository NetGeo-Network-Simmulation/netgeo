"""High-fidelity device builders on the fidelity library (Cisco C9300-48P, MikroTik CCR2116, Ruckus ICX 7850-32Q).

Port coordinates come from `fidelity_spec` so the Blender geometry, the silkscreen
texture and the click-to-connect anchors in rack3d.ts all agree. Envelopes,
inventories and port counts are the vendor-verified numbers already documented in
`build_assets.py`; offsets, colours and decorative parts are proportional cues.
No vendor photo, CAD or artwork is read or embedded; the logos are vector
re-drawings (trademark_pending).
"""
import math
import os

import bpy
import fidelity as fx
import fidelity_spec as spec
from mathutils import Vector


def _chassis(m, sku, f0, r0, ch=.8, top_hole=None, rear_outset=0.0):
    """Plates, skirts and the chamfered shell tub. Returns (front, rear) panels.
    The shell stops 2 mm inside the plates (their skirts close the gap), so no
    face is coplanar with another. `top_hole` = (x, y, w, l) leaves a recess for a cover."""
    W, H = sku['W'], sku['H']
    hx, hz, ya, yb = W / 2, H / 2, f0 + 2, r0 - 2
    plate = [(-hx + ch, ya), (hx - ch, ya), (hx - ch, yb), (-hx + ch, yb)]
    holes = []
    if top_hole:
        x, y, w, l = top_hole
        holes = [fx.rect_poly(x, y, w, l)]
    m.fill('face', [plate] + holes, hz, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
    for s in (-1, 1):
        m.face('shell', [(s * hx, ya, -hz + ch), (s * hx, yb, -hz + ch), (s * hx, yb, hz - ch), (s * hx, ya, hz - ch)], (0, 0), Vector((s, 0, 0)))
        for sz in (-1, 1):
            m.face('shell', [(s * hx, ya, sz * (hz - ch)), (s * hx, yb, sz * (hz - ch)), (s * (hx - ch), yb, sz * hz),
                             (s * (hx - ch), ya, sz * hz)], (0, 0), Vector((s, 0, sz)))
    m.face('shell', [(-hx + ch, ya, -hz), (hx - ch, ya, -hz), (hx - ch, yb, -hz), (-hx + ch, yb, -hz)], (0, 0), Vector((0, 0, -1)))
    front = fx.Panel(m, f0, -1, lambda x, y, z: spec.uv_front(sku, x, z), W, H)
    rear = fx.Panel(m, r0, 1, lambda x, y, z: spec.uv_rear(sku, x, z), W, H, outset=rear_outset)
    return front, rear


def _ears(m, sku, f0, sw):
    W, H = sku['W'], sku['H']
    for side in (-1, 1):
        fx.rack_ear(m, side, f0, W, (482.6 - W) / 2, H, sw)


def _finish(m, sku, front, rear, out, names=None, anchors=()):
    fx.logo(front, sku)
    for p in (front, rear):
        p.build()
    mats = fx.make_materials(sku['prefix'], sku['skin'])
    objs = m.finish(mats, names)
    for name, location in anchors:
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector(location) * .001
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)
    return objs


def build_c9300(out):
    """Catalyst C9300-48P + C9300-NM-8X: 48 RJ45 (two rows of 24), 8 SFP+ module, USB/console/LED cluster, rear fans + PSU."""
    sku = spec.c9300()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -224.5, 184.5
    front, rear = _chassis(m, sku, f0, r0)  # bare chassis: rear features stay inside the 409 mm envelope
    _ears(m, sku, f0, spec.SKINS['cisco']['ear'])
    for x, z in sku['rj45']:
        fx.rj45(front, x, z)
    for x, z in sku['sfpp']:
        fx.sfp_cage(front, x, z, 14.0, 8.95)
    for x in (148.7, 213.3):
        fx.screw(front, x, 0, r=1.45)
    for x, sw in zip((-216, -208, -200, -192, -184), ('led-green', 'led-green', 'led-off', 'led-off', 'led-off')):
        fx.led(front, x, 7.2, sw)
    fx.button(front, -216, -8, 2.3)
    fx.micro_usb(front, -207, -8, 7.4, 3.8)
    fx.usb_a(front, -194, -8, 10.5, 5.4, tongue='usb-white')
    fan_x = (-183, -133, -83)
    for x in fan_x:
        rear.hole(fx.rect_poly(x, 0, 46, 34))
    fx.rj45_console(rear, -50, 8.5)
    fx.rj45(rear, -37, 8.5)
    fx.usb_a(rear, -23, 8.5, 13, 7)
    fx.led(rear, -50, -9, 'led-off')
    for x in (-2.5, 22):
        fx.socket(rear, x, 0, 22, 9.5)
    for z in (8, -8):
        fx.socket(rear, 41, z, 9, 6.4)
    for z in (6, -6):
        fx.screw(rear, -216, z, r=1.8)
    psu_x = (174.5, 91)
    for x in psu_x:
        rear.hole(fx.rect_poly(x, 0, 79, 34))
    anchors = [(f'psu_bay_{i + 1}', (x, r0 + 40, 0)) for i, x in enumerate(psu_x)]
    anchors += [(f'fan_bay_{i + 1}', (x, r0 + 14.5, 0)) for i, x in enumerate(fan_x)]
    return _finish(m, sku, front, rear, out, {'shell': 'c9300-48p-chassis'}, anchors)


def build_ccr2116(out):
    """CCR2116-12G-4S+: 4 SFP+, 12 RJ45 with link LEDs, MGMT, console, USB, status LEDs, top M.2 cover, rear 2 PSU + 4 fans."""
    sku = spec.ccr2116()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -99.5, 99.5
    cover = (110, 10, 95, 80)
    front, rear = _chassis(m, sku, f0, r0, top_hole=cover)
    _ears(m, sku, f0, spec.SKINS['mikrotik']['ear'])
    for x, z in sku['sfp']:
        fx.sfp_cage(front, x, z, 13.4, 8.5)
    for x, z in sku['eth']:
        fx.rj45(front, x, z, leds=('led-off', 'led-off'))
    fx.rj45(front, -6, 8.2, leds=('led-off', 'led-off'))
    fx.rj45(front, 13, 8.2)
    fx.usb_a(front, 32, 8.2, 13, 7)
    for x, sw in zip((48, 58, 68, 78), ('led-green', 'led-off', 'led-off', 'led-off')):
        fx.led(front, x, -8.2, sw)
    fx.button(front, 92, -8.2, 2.1)
    for x in (-25, 35, 95, 155):
        fx.fan_tray(rear, x, 0, 40, 36, 14.5)
    m.part = 'rear-psu-1'
    fx.psu_module(rear, -156, 0, 52, 34, 2.5)
    m.part = 'rear-psu-2'
    fx.psu_module(rear, -95, 0, 52, 34, 2.5)
    m.part = 'm2-access-panel'
    hz = sku['H'] / 2
    x, y, w, l = cover
    m.fill('detail', [fx.rect_poly(x, y, w, l)], hz - .3, 1, 'sticker', plane='z')
    for (xa, ya), (xb, yb) in zip(fx.rect_poly(x, y, w, l), fx.rect_poly(x, y, w, l)[1:] + fx.rect_poly(x, y, w, l)[:1]):
        m.quad('cavity-wall', [(xa, ya, hz), (xb, yb, hz), (xb, yb, hz - .3), (xa, ya, hz - .3)], Vector((yb - ya, xa - xb, 0)))
    for sx in (-1, 1):
        for sy in (-1, 1):
            m.box('screw', (x + sx * (w / 2 - 5), y + sy * (l / 2 - 5), hz - .4), (3.0, 3.0, .4), skip='-z')
    m.part = None
    return _finish(m, sku, front, rear, out)


def build_icx7850(out):
    """RUCKUS ICX 7850-32Q: 32 QSFP28 in two rows of 16, mgmt/console/USB cluster, rear 2 PSU + 6 fan trays."""
    sku = spec.icx7850()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -222.25, 222.25
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, spec.SKINS['ruckus']['ear'])
    for x, z in sku['qsfp']:
        fx.qsfp_cage(front, x, z)
    fx.led(front, -208, 19.2, 'led-green')
    fx.led(front, -198, 19.2, 'led-off')
    fx.rj45(front, -208, 8.2, leds=('led-off', 'led-off'))
    fx.rj45_console(front, -192, 8.2)
    fx.usb_a(front, -208, -8.2, 13, 7)
    fx.usb_c(front, -193, -8.2)
    fx.reset_pinhole(front, -177, -8.2)
    for x in (-170, -95):
        fx.psu_module(rear, x, 0, 60, 36, 2.5)
    for i in range(6):
        fx.fan_tray(rear, -30 + i * 40, 0, 34, 36, 14.5)
    return _finish(m, sku, front, rear, out)


def _extras(front, items):
    """Console / mgmt / USB / reset / SIM / LED parts listed in the SKU spec (kind 'led-*' = status LED)."""
    for kind, x, z, *_ in items:
        if kind.startswith('led'):
            fx.led(front, x, z, kind)
        elif kind == 'rj45':
            fx.rj45(front, x, z, leds=('led-off', 'led-off'))
        elif kind == 'console':
            fx.rj45_console(front, x, z)
        elif kind == 'usb':
            fx.usb_a(front, x, z, 13, 7)
        elif kind == 'usbc':
            fx.usb_c(front, x, z)
        elif kind == 'reset':
            fx.reset_pinhole(front, x, z)
        elif kind == 'sim':
            fx.socket(front, x, z, 13, 3.6, depth=5)


def _ap_shell(m, sku, f0, r0):
    """Chamfered-corner housing for APs / CPEs: the walls follow the front plate outline, so nothing overhangs."""
    c, outer = sku['chamfer'], fx.rect_poly(0, 0, sku['W'], sku['H'], chamfer=sku['chamfer'])
    for (x0, z0), (x1, z1) in zip(outer, outer[1:] + outer[:1]):
        m.face('shell', [(x0, f0 + 2, z0), (x1, f0 + 2, z1), (x1, r0 - 2, z1), (x0, r0 - 2, z0)], (0, 0),
               Vector((z1 - z0, 0, x0 - x1)))
    return (fx.Panel(m, f0, -1, lambda x, y, z: spec.uv_front(sku, x, z), sku['W'], sku['H'], chamfer=c),
            fx.Panel(m, r0, 1, lambda x, y, z: spec.uv_rear(sku, x, z), sku['W'], sku['H'], chamfer=c))


def _build_rollout(key, out):
    """Build one R1 data-driven SKU with the same merged primitive library as the pilots."""
    sku = spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    if sku.get('round'):
        rx, ry, hz = sku['W'] / 2, sku['L'] / 2, sku['H'] / 2
        seg = 128  # 64 showed visible flat-shading bands on the side wall
        ring = [(rx * math.cos(2 * math.pi * i / seg), ry * math.sin(2 * math.pi * i / seg)) for i in range(seg)]
        logo_w, logo_h = 70, 16
        logo_hole = fx.rect_poly(0, 20, logo_w, logo_h)
        m.fill('face', [ring, logo_hole], hz, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
        m.fill('shell', [ring], -hz, -1, spec.swatch_uv('ear-white'), plane='z')
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            if min(y0, y1) < -ry + 2 and abs((x0 + x1) / 2) < 24:
                continue
            m.face('shell', [(x0, y0, -hz), (x1, y1, -hz), (x1, y1, hz), (x0, y0, hz)],
                   (0, 0), Vector((x0 + x1, y0 + y1, 0)))
        m.part = 'logo'
        m.face('logo', [(-logo_w / 2, 20 - logo_h / 2, hz), (logo_w / 2, 20 - logo_h / 2, hz),
                        (logo_w / 2, 20 + logo_h / 2, hz), (-logo_w / 2, 20 + logo_h / 2, hz)],
               lambda x, y, z: ((x / logo_w) + .5, (y - 20) / logo_h + .5), Vector((0, 0, 1)))
        m.part = None
        port_panel = fx.Panel(m, -ry + .5, -1, spec.swatch_uv('ear-white'), 42, 22, chamfer=4)
        for x in (-10, 10):
            fx.rj45(port_panel, x, 0, leds=('led-off', 'led-off'))
        port_panel.build()
        for z in (-17.5, 17.5):
            m.box('ear-white', (0, -ry + 1, z), (48, 2, 13), skip='+y')
        for x in (-23, 23):
            m.box('ear-white', (x, -ry + 1, 0), (4, 2, 22), skip='+y')
        objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
        fx.export(objs, out)
        return objs
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    if sku.get('ap'):
        front, rear = _ap_shell(m, sku, f0, r0)
    else:
        front, rear = _chassis(m, sku, f0, r0)
        if sku.get('ears', sku['W'] > 300):
            _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])
    if key == 'rb5009':
        for i in range(21):
            x = -103 + i * 10.3
            m.box('psu-body', (x, 20, 9), (3.3, 73, 4), skip='-z')
        fx.socket(front, -100, 0, 7, 8, depth=5)
        fx.usb_a(front, -61, 0, 12, 7)
        m.box('contact-gold', (-61, f0 + 3.8, -1.8), (8.5, 5.5, 1.1), skip='+y -z')
        m.box('led-green', (sku['W'] / 2 - .5, 30, -1), (1, 10, 8), skip='+x')
    for kind, points in sku.get('ports', {}).items():
        for x, z in points:
            if kind == 'rj45':
                fx.rj45(front, x, z, leds=('led-off', 'led-off'))
            elif kind in ('sfp', 'sfp28'):
                fx.sfp_cage(front, x, z, 13.4, 8.5)
            else:
                fx.qsfp_cage(front, x, z)
    _extras(front, sku.get('extras', ()))
    for kind, x, z, w, h in sku.get('bays', []):
        fx.blank_plate(front, x, z, w, h, 2.5)
    anchors = []
    frus = sku.get('rear_frus', {})
    for i, x in enumerate(frus.get('psu', []), 1):
        rear.hole(fx.rect_poly(x, 0, 68, 34))
        anchors.append((f'psu_bay_{i}', (x, r0, 0)))
    for i, x in enumerate(frus.get('fan', []), 1):
        rear.hole(fx.rect_poly(x, 0, sku.get('fan_width', 44), 34))
        anchors.append((f'fan_bay_{i}', (x, r0, 0)))
    if sku.get('screws', True):
        for x in (-sku['W'] / 2 + 10, sku['W'] / 2 - 10):
            fx.screw(front, x, sku['H'] / 2 - 6, r=1.25)
            fx.screw(front, x, -sku['H'] / 2 + 6, r=1.25)
    return _finish(m, sku, front, rear, out, anchors=anchors)


def build_asr9006(out):
    """ASR 9006: fan-tray band, a recessed card cage holding two RSPs and four line-card slots, air-filter band.
    Cards are real panels set 4 mm behind the plate: ejector levers, RJ45/USB on the RSPs, 24 SFP+ on LC0."""
    sku = spec.asr9006()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, spec.SKINS['cisco']['ear'])
    fx.socket(front, 0, 0, 396, 304, depth=90)
    cards = []
    for kind, cx, _ in sku['cards']:
        card = fx.Panel(m, f0 + 4, -1, lambda x, y, z: spec.uv_front(sku, x, z), sku['W'], sku['H'], skirt=14)
        card.outer = fx.rect_poly(cx, 0, 60, 288, chamfer=1.0)
        if kind == 'rsp':
            for i in range(4):
                (fx.rj45_console if i == 2 else fx.rj45)(card, cx - 8, 100 - 15 * i)
            fx.usb_a(card, cx - 8, 40, 13, 7)
            for i, sw in enumerate(('led-green', 'led-green', 'led-off', 'led-off')):
                fx.led(card, cx - 16 + i * 10.7, 15, sw)
        elif kind == 'lc24':
            for r in range(12):
                for c in (0, 1):
                    fx.sfp_cage(card, cx + (-8 if c == 0 else 8), 106 - 19 * r, 13.4, 8.5)
            for i, sw in enumerate(('led-green', 'led-green', 'led-off')):
                fx.led(card, cx - 10 + i * 10, -113, sw)
        for z in (137.5, -137.5):
            m.box('nickel-dark', (cx, f0 + 3.2, z), (40, 1.6, 7), skip='+y')
        cards.append(card)
    fx.logo(front, sku)
    for p in [front, rear, *cards]:
        p.build()
    objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
    fx.export(objs, out)
    return objs


def _rollout(key):
    return lambda out: _build_rollout(key, out)


BUILDERS = {
    'c9300': (build_c9300, os.path.join('brands', 'cisco', 'c9300-48p-nm8x.glb')),
    'c8235': (_rollout('c8235'), os.path.join('brands', 'cisco', 'c8235-e-g2.glb')),
    'c9500': (_rollout('c9500'), os.path.join('brands', 'cisco', 'c9500-32c.glb')),
    'asr9006': (build_asr9006, os.path.join('brands', 'cisco', 'asr9006.glb')),
    'c9166': (_rollout('c9166'), os.path.join('brands', 'cisco', 'c9166.glb')),
    'mx204': (_rollout('mx204'), os.path.join('brands', 'juniper', 'mx204.glb')),
    'qfx5120': (_rollout('qfx5120'), os.path.join('brands', 'juniper', 'qfx5120-48y.glb')),
    'ccr2004': (_rollout('ccr2004'), os.path.join('brands', 'mikrotik', 'ccr2004-1g-12s-2xs.glb')),
    'ccr2116': (build_ccr2116, os.path.join('brands', 'mikrotik', 'ccr2116-12g-4splus.glb')),
    'crs326': (_rollout('crs326'), os.path.join('brands', 'mikrotik', 'crs326-24s-2q.glb')),
    'rb5009': (_rollout('rb5009'), os.path.join('brands', 'mikrotik', 'rb5009ug-s-in.glb')),
    'hex': (_rollout('hex'), os.path.join('brands', 'mikrotik', 'hex-rb750gr3.glb')),
    'cap-ax': (_rollout('cap-ax'), os.path.join('brands', 'mikrotik', 'cap-ax.glb')),
    'ltap': (_rollout('ltap'), os.path.join('brands', 'mikrotik', 'ltap-lte7-kit.glb')),
    'icx7850': (build_icx7850, os.path.join('brands', 'ruckus', 'icx7850-32q.glb')),
    'huawei-bbu5900': (_rollout('huawei-bbu5900'), os.path.join('brands', 'huawei', 'bbu5900.glb')),
    'huawei-ma5800-x7': (_rollout('huawei-ma5800-x7'), os.path.join('brands', 'huawei', 'ma5800-x7.glb')),
    'huawei-ma5800-x2': (_rollout('huawei-ma5800-x2'), os.path.join('brands', 'huawei', 'ma5800-x2.glb')),
    'huawei-ne40e': (_rollout('huawei-ne40e'), os.path.join('brands', 'huawei', 'ne40e-m2k.glb')),
    'huawei-s5735': (_rollout('huawei-s5735'), os.path.join('brands', 'huawei', 's5735-l48t4s-a-v2.glb')),
    'huawei-eg8145': (_rollout('huawei-eg8145'), os.path.join('brands', 'huawei', 'eg8145x6-10.glb')),
    'nokia-lightspan-fx16': (_rollout('nokia-lightspan-fx16'), os.path.join('brands', 'nokia', 'lightspan-fx16.glb')),
    'nokia-1830-pss32': (_rollout('nokia-1830-pss32'), os.path.join('brands', 'nokia', '1830-pss32.glb')),
    'zte-c620': (_rollout('zte-c620'), os.path.join('brands', 'zte', 'zxa10-c620.glb')),
    'zte-f6600p': (_rollout('zte-f6600p'), os.path.join('brands', 'zte', 'f6600p.glb')),
    'arista-7050sx3': (_rollout('arista-7050sx3'), os.path.join('brands', 'arista', '7050sx3-48yc8c.glb')),
    'arista-7050cx3': (_rollout('arista-7050cx3'), os.path.join('brands', 'arista', '7050cx3-32c.glb')),
}


def _module(out, kind, width, height, depth, inlet=True):
    """Standalone rear FRU, origin at its host bay's exterior face."""
    sku = spec.c9300()
    m = fx.Model('c9300', sku)
    # y=0.1 puts the recessed (inn .1) PSU/blank face exactly on the bay anchor; fans draw from y=0.
    panel = fx.Panel(m, 0 if kind == 'fan' else .1, 1, lambda x, y, z: spec.swatch_uv('psu-body'), width, height)
    if kind == 'psu':
        fx.psu_module(panel, 0, 0, width, height, depth, inlet=inlet)
    elif kind == 'fan':
        fx.fan_tray(panel, 0, 0, width, height, depth)
    else:
        fx.blank_plate(panel, 0, 0, width, height, min(depth, 5))
    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    fx.export(objs, out)


MODULE_BUILDERS = {
    'pwr-c1-715wac-p': ('psu', 79, 34, 40, True),
    'pwr-c1-715wac': ('psu', 79, 34, 40, True),
    'pwr-c1-1100wac-p': ('psu', 79, 34, 40, True),
    'pwr-c1-1100wac': ('psu', 79, 34, 40, True),
    'pwr-c1-blank': ('blank', 79, 34, 5, False),
    'fan-t2': ('fan', 46, 34, 14.5, False),
    'jpsu-650w-ac-ao': ('psu', 74, 34, 180, True),
    'jpsu-650w-dc-afo': ('psu', 74, 34, 180, False),
    'jnp-pwr-blnk-1': ('blank', 74, 34, 5, False),
    'jnp-fan-1ru': ('fan', 48, 34, 90, False),
    'pwr-500ac-f': ('psu', 68, 34, 180, True),
    'pwr-500ac-r': ('psu', 68, 34, 180, True),
    'pwr-500-dc-f': ('psu', 68, 34, 180, False),
    'pwr-500-dc-r': ('psu', 68, 34, 180, False),
    'fan-7000h-f': ('fan', 40, 34, 14.5, False),
    'fan-7000h-r': ('fan', 40, 34, 14.5, False),
    'pwr-511-ac-red': ('psu', 68, 34, 180, True),
    'pwr-511-ac-blue': ('psu', 68, 34, 180, True),
    'pwr-511-dc-red': ('psu', 68, 34, 180, False),
    'pwr-511-dc-blue': ('psu', 68, 34, 180, False),
    'fan-7011m-f': ('fan', 40, 34, 14.5, False),
    'fan-7011m-r': ('fan', 40, 34, 14.5, False),
    'h901pila': ('psu', 68, 60, 180, False),
    'h902pila': ('psu', 68, 60, 180, False),
    'cr5b2pwrac01': ('psu', 68, 60, 180, True),
    'cr5b2pwrdc01': ('psu', 68, 60, 180, False),
}


def build_module_assets(out_dir, only=()):
    for key, args in MODULE_BUILDERS.items():
        if not only or key in only:
            _module(os.path.join(out_dir, f'{key}.glb'), *args)
