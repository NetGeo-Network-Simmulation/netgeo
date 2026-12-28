"""High-fidelity device builders on the fidelity library (Cisco C9300-48P, MikroTik CCR2116, Ruckus ICX 7850-32Q).

Port coordinates come from `fidelity_spec` so the Blender geometry, the silkscreen
texture and the click-to-connect anchors in rack3d.ts all agree. Envelopes,
inventories and port counts are the vendor-verified numbers already documented in
`build_assets.py`; offsets, colours and decorative parts are proportional cues.
No vendor photo, CAD or artwork is read or embedded; the logos are vector
re-drawings (trademark_pending).
"""
import json
import math
import os

import bpy
import fidelity as fx
import fidelity_k79 as fk79
import fidelity_spec as spec
import rack_models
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
    ear_width = (482.6 - W) / 2
    if ear_width <= 0:
        return
    for side in (-1, 1):
        fx.rack_ear(m, side, f0, W, ear_width, H, sw)


_SYS_NAMES = {'PWR': 'power', 'ID': 'uid', 'UID': 'uid', 'RST': 'reset', 'RESET': 'reset', 'SYS': 'sys', 'MODE': 'mode', 'ST': 'status'}


def _sys_name(label):
    return _SYS_NAMES.get(label.upper(), label.lower().replace(' ', '_').replace('/', '_'))


def _emit_hooks(m, sku, front, rear):
    """Turn `sku['hooks']` (fidelity_spec.Hooks) into named empties / LED quads on the front or rear plane."""
    planes = {'front': front, 'rear': rear}
    for item in sku.get('hooks', ()):
        if item['plane'] == 'top':  # no connector on a panel: a virtual port (radio) anchored at the top face; z = depth
            m.empty(item['name'], item['x'], item['z'], sku['H'] / 2, **item['extras'], plane='top')
            continue
        p = planes[item['plane']]
        if item['t'] == 'led':
            m.led_quad(item['name'], p, item['x'], item['z'], item['w'], item['h'], item['sw'], plane=item['plane'], **item['extras'])
        else:
            m.empty(item['name'], item['x'], p.y, item['z'], plane=item['plane'], **item['extras'])


def _finish(m, sku, front, rear, out, names=None, anchors=(), shift_z=0.0):
    fx.logo(front, sku)
    fx.vent_geo(front, sku.get('vent_geo', ()))
    if not sku.get('ap'):
        fx.case_screws(rear, sku['W'], sku['H'])
    legends = [fx.rect_poly(x, z, len(text) * size * .95, size * 1.8) for kind, x, z, text, size, *_ in (i for i in sku['rear'] if i[0] == 'text')]
    for field in sku.get('rear_vents', ()):
        fx.vent_field(rear, *field, keep=legends)
    for p in (front, rear):
        p.build()
    mats = fx.make_materials(sku['prefix'], sku['skin'])
    objs = m.finish(mats, names)
    for anchor_spec in anchors:
        name, location, *metadata = anchor_spec
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector(location) * .001
        if metadata and not isinstance(metadata[0], dict):
            anchor.scale = Vector(metadata.pop(0))
        if metadata:
            for key, value in metadata[0].items():
                anchor[key] = value
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    if shift_z:  # recentres a body that hangs a cord boot below it, so the GLB origin stays the bbox centre
        for obj in objs:
            obj.location.z += shift_z * .001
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
    # The uplink face is a removable network module, not chassis geometry.
    front.hole(fx.rect_poly(181, 0, 69, 36, chamfer=.8))
    for x in (148.7, 213.3):
        fx.screw(front, x, 0, r=1.45)
    fx.button(front, -218.5, 17.5, 2.3)  # system LEDs are the led_sys_* quads from the hooks
    fx.micro_usb(front, -153.4, 17.5, 7.4, 3.8)
    fx.usb_a(front, -138.4, 17.5, 10.5, 5.4, tongue='usb-white')
    fan_x = (-183, -133, -83)
    for x in fan_x:
        rear.hole(fx.rect_poly(x, 0, 43.9, 41.1))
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
        rear.hole(fx.rect_poly(x, 0, 82.55, 40.1))
    anchors = [(f'psu_bay_{i + 1}', (x, r0 + 40, 0)) for i, x in enumerate(psu_x)]
    anchors += [(f'fan_bay_{i + 1}', (x, r0, 0)) for i, x in enumerate(fan_x)]
    anchors.append(('slot_nm', (181, f0 + .1, 0)))
    _emit_hooks(m, sku, front, rear)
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
        fx.sfp_cage(front, x, z)
    for x, z in sku['eth']:
        fx.rj45(front, x, z)  # link/act LEDs are the led_pNNN_* quads from the hooks
    fx.rj45(front, 45.4, -9.1)
    fx.rj45_console(front, 45.4, 5.4)
    fx.usb_a(front, 60.1, -7.5, 13, 7)
    fx.button(front, 69.2, -9.0, 2.1, 'mode')
    fx.reset_pinhole(front, 79.0, -9.0)
    for x in sku['fan_x']:
        fx.fan_tray(rear, x, 0, 40, 36, 14.5)
    # PSU bays are open (UP1302C-12 module GLB seats at psu_bay_N); the module is 55 x 34 mm (V, MikroTik manual)
    anchors = []
    for i, x in enumerate(sku['rear_psu_x'], 1):
        rear.hole(fx.rect_poly(x, 0, 55, 34))
        anchors.append((f'psu_bay_{i}', (x, r0, 0)))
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
    _emit_hooks(m, sku, front, rear)
    return _finish(m, sku, front, rear, out, anchors=anchors)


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
    anchors = []
    for i, x in enumerate(sku['rear_frus']['psu'], 1):  # RPS19 supplies and ICX-FAN12 trays are separate FRU GLBs
        rear.hole(fx.rect_poly(x, 0, *sku['psu_wh']))
        rear.mark('bay')
        anchors.append((f'psu_bay_{i}', (x, r0, 0)))
    for i, x in enumerate(sku['rear_frus']['fan'], 1):
        rear.hole(fx.rect_poly(x, 0, *sku['fan_wh']))
        rear.mark('bay')
        anchors.append((f'fan_bay_{i}', (x, r0, 0)))
    return _finish(m, sku, front, rear, out, anchors=anchors)


def _extras(front, items):
    """Console / mgmt / USB / reset / SIM / LED parts listed in the SKU spec (kind 'led-*' = status LED)."""
    hooked = front.m.sku.get('hook_leds')
    for kind, x, z, *rest in items:
        label = rest[0] if rest else ''
        if hooked and kind.startswith('led') and label:
            name = f'led_sys_{_sys_name(label)}'
            front.m.led_quad(name + '_2' * sum(n == name for n, _, _ in front.m.empties), front, x, z, 1.9, 1.9, kind, plane='front', palette=kind)
        elif hooked and kind == 'button' and label:
            fx.button(front, x, z, 2.1)
            front.m.empty(f'btn_{_sys_name(label)}', x, front.y, z, plane='front', action=_sys_name(label), travel_mm=.9, latch='momentary')
        elif kind.startswith('led'):
            fx.led(front, x, z, kind)
        elif kind.startswith('term'):  # pluggable screw terminal, 'term12' = 12 poles
            poles = int(kind[4:] or 2)
            fx.terminal_block(front, x, z, max(22, 4 * poles), 11, poles, depth=8)
        elif kind == 'sma':
            fx.pit(front, fx.circle_poly(x, z, 5.0, 16), 5.0)
            front.m.frustum('contact-gold', 'bore', x, front.inn(5.0), z, 3.2, 3.0, 4.9, front.side, n=14)
        elif kind == 'rj45':
            fx.rj45(front, x, z, leds=('led-off', 'led-off'))
        elif kind == 'rj45n':
            fx.rj45(front, x, z)
        elif kind == 'micro':
            fx.micro_usb(front, x, z)
        elif kind == 'button':
            fx.button(front, x, z, 2.1, {'PWR': 'power'}.get(label))
        elif kind == 'lcm':
            fx.lcm(front, x, z)
        elif kind == 'console':
            fx.rj45_console(front, x, z)
        elif kind == 'usb':
            fx.usb_a(front, x, z, 13, 7)
        elif kind == 'usbc':
            fx.usb_c(front, x, z)
        elif kind == 'dcblock':
            # Small keyed telecom DC feed used by fixed -48 V equipment.
            # It is deliberately not an IEC/round barrel connector.
            fx.socket(front, x, z, 10, 9, ring='rubber', depth=5)
        elif kind == 'reset':
            fx.reset_pinhole(front, x, z)
        elif kind == 'dc':
            fx.dc_jack(front, x, z)
        elif kind in ('sfp', 'sfp28'):
            fx.sfp_cage(front, x, z)
        elif kind == 'sim':
            fx.socket(front, x, z, 13, 3.6, depth=5)


def _ports(plate, groups, populated=None, cards=()):
    """Connectors on a plate, or on the board in it (`cards`) that covers their place."""
    populated = populated or {}
    named = plate.m.sku.get('named_port_parts', {})
    for kind, points in groups.items():
        for index, (x, z) in enumerate(points):
            panel = next((c for c in cards if abs(x - (c.outer[0][0] + c.outer[2][0]) / 2) < c.W / 2 and abs(z - (c.outer[0][1] + c.outer[2][1]) / 2) < c.H / 2), plate)
            tag = index < len(named.get(kind, ()))
            if tag:
                panel.m.begin_group()
            if kind == 'rj45':
                fx.rj45(panel, x, z, leds=None if panel.m.sku.get('hook_leds') else ('led-off', 'led-off'))
            elif kind == 'voice':
                fx.rj45(panel, x, z, w=9.85, h=6.6, contacts=False)
            elif kind == 'sc':
                fx.sc_apc(panel, x, z)
            elif kind in ('sfp', 'sfp28'):
                fx.sfp_cage(panel, x, z, populated=populated.get(kind))
            elif kind == 'qsfpdd':
                fx.qsfp_cage(panel, x, z, 18.4, 10.2, populated=populated.get(kind))
            elif kind == 'osfp':
                fx.qsfp_cage(panel, x, z, 20.8, 11.6, populated=populated.get(kind))
            else:
                fx.qsfp_cage(panel, x, z, populated=populated.get(kind))
            if tag:
                panel.m.end_group(index + 1)


def _card(m, front, x, z, w, h, items=(), sw='blank-plate', handle='psu-handle'):
    """A board seated 3 mm inside the shelf: its own plate with ejector levers, captive screws, two status lights and the connectors
    in `items` (kind, count), which are cut into that plate. Returns the plate and the (kind, x, z) of every connector."""
    opening = front.hole(fx.rect_poly(x, z, w, h, chamfer=.6))
    y, tall = front.y + 3.0, h > w
    m.wall('cavity-wall', opening, front.y, y, inward=True)
    card = fx.Card(m, y, x, z, w - .1, h - .1, sw)
    kinds = [kind for kind, count in items for _ in range(count) if kind != 'led']
    cols = max(1, min(6, len(kinds), int((w - 24) // 19) + 1)) if kinds else 1
    rows = math.ceil(len(kinds) / cols)
    pitch_z = min(20, (h - 40 if tall else h - 14) / max(1, rows - 1))
    placed = [(kind, x + (i % cols - (cols - 1) / 2) * 19, z + ((rows - 1) / 2 - i // cols) * pitch_z) for i, kind in enumerate(kinds)]
    lite = m.sku.get('lite_ports', False)
    for kind, px, pz in placed:
        if kind == 'rj45':
            fx.rj45(card, px, pz)
        elif kind == 'usb':
            fx.usb_a(card, px, pz)
        elif kind == 'dc':
            fx.terminal_block(card, px, pz, 22, 13, 2, depth=8)
        elif kind == 'fan':
            fx.fan_tray(card, px, pz, w - 6, min(w, h) - 6, r=min(w, h) / 2 - 5)
        elif kind in ('lc', 'sfp'):
            fx.sfp_cage(card, px, pz, lite=lite)
        else:
            fx.qsfp_cage(card, px, pz, lite=lite)
    for sgn in (-1, 1):
        ex, ez = (x, z + sgn * (h / 2 - 5)) if tall else (x + sgn * (w / 2 - 4), z)
        m.box(handle, (ex, y - 1.4, ez), (w * .55, 2.8, 4) if tall else (4, 2.8, h * .62), skip='+y')
        sx, sz = (x - w * .3, z + sgn * (h / 2 - 11)) if tall else (x + sgn * (w / 2 - 9.5), z + h / 2 - 4)
        if fx.clear(card, sx, sz, 1.6, 1.6):
            fx.screw(card, sx, sz, r=1.3)
    for i, lamp in enumerate(('led-green', 'led-off')):
        lx, lz = (x + 1 + i * 4, z + h / 2 - 11) if tall else (x - w / 2 + 14 + i * 4.5, z + h / 2 - 4)
        if fx.clear(card, lx, lz, 1, 1):
            fx.led(card, lx, lz, lamp, r=.8)
    return card, placed


def _ap_shell(m, sku, f0, r0):
    """Chamfered-corner housing for APs / CPEs: the walls follow the front plate outline, so nothing overhangs."""
    c, outer = sku['chamfer'], fx.rect_poly(0, 0, sku['W'], sku['H'], chamfer=sku['chamfer'])
    for (x0, z0), (x1, z1) in zip(outer, outer[1:] + outer[:1]):
        m.face('shell', [(x0, f0 + 2, z0), (x1, f0 + 2, z1), (x1, r0 - 2, z1), (x0, r0 - 2, z0)], (0, 0),
               Vector((z1 - z0, 0, x0 - x1)))
    return (fx.Panel(m, f0, -1, lambda x, y, z: spec.uv_front(sku, x, z), sku['W'], sku['H'], chamfer=c),
            fx.Panel(m, r0, 1, lambda x, y, z: spec.uv_rear(sku, x, z), sku['W'], sku['H'], chamfer=c))


def _top_lamp(m, name, x, y, z, palette):
    """System light on the top face."""
    m.leds.append(([(x + 2 * a, y + 2 * b, z) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], palette, Vector((0, 0, 1))))
    m.empty(f'led_sys_{name}', x, y, z, led_index=len(m.leds) - 1, palette=palette, plane='top')


def _ap_underside(m, sku, outline):
    """Base of a ceiling access point: a mounting plate with keyholes seated in the base, and the connectors on the -y wall of a pocket
    in it, so that the cable leaves downward into the ceiling. `underside`: what the data sheet lists besides the RJ45s (dc, usb, reset).
    Where the pocket lies is authored (UNVERIFIED) unless the spec gives `port_panel_y`. Returns the wall and the height of the ports."""
    hz, r = sku['H'] / 2, min(sku['W'], sku['L']) / 2
    points = [x for x, _ in sku.get('ports', {}).get('rj45', ())]
    row = [('rj45', x) for x in points] + [(kind, points[-1] + 15.5 * (i + 1)) for i, kind in enumerate(sku.get('underside', ()))]
    if not sku.get('port_panel_y'):  # a measured row stays where it is
        mid = (row[0][1] + row[-1][1]) / 2
        row = [(kind, x - mid) for kind, x in row]
    xa, xb = row[0][1] - 12, row[-1][1] + 12
    depth, height = 20.0, min(15.0, sku['H'] - 11)
    y1 = min(0.0, sku.get('port_panel_y', r * .08) + depth / 2)
    y0, z1, white = y1 - depth, -hz + height, spec.swatch_uv('ear-white')
    pocket, r_out = [(xa, y0), (xb, y0), (xb, y1), (xa, y1)], r * .62
    disc = fx.circle_poly(0, 0, r_out, 48)
    keys = [fx.circle_poly(sx * r_out * .74, sy * r_out * .5, 4.5, 14) for sx in (-1, 1) for sy in (-1, 1)]
    m.fill('shell', [outline, disc], -hz, -1, white, plane='z')
    m.fill('shell', [disc, pocket], -hz + 3.0, -1, white, plane='z')
    m.fill('detail', [fx.circle_poly(0, 0, r_out - 1.0, 48), pocket, *keys], -hz + 1.0, -1, 'ear-silver', plane='z')
    for (ax, ay), (bx, by) in zip(disc, disc[1:] + disc[:1]):
        m.face('shell', [(ax, ay, -hz), (bx, by, -hz), (bx, by, -hz + 3), (ax, ay, -hz + 3)], white, Vector((-ax, -ay, 0)))
    for (ax, ay), (bx, by) in zip(pocket[1:], pocket[2:] + pocket[:1]):  # the ports' own wall closes the fourth side
        m.face('shell', [(ax, ay, -hz + 1), (bx, by, -hz + 1), (bx, by, z1), (ax, ay, z1)], white, Vector((ay - by, bx - ax, 0)))
    m.face('shell', [(x, y, z1) for x, y in pocket], white, Vector((0, 0, -1)))
    port_z = -hz + height / 2 + .5
    wall = fx.Panel(m, y0 + .6, 1, lambda x, y, z: white, xb - xa, height, chamfer=0)
    wall.outer, wall.name = fx.rect_poly((xa + xb) / 2, -hz + height / 2 + .5, xb - xa, height - 1), 'bottom'
    for kind, x in row:
        if kind == 'rj45':
            fx.rj45(wall, x, port_z)
        elif kind == 'dc':
            fx.dc_jack(wall, x, port_z)
        elif kind == 'usb':
            fx.usb_a(wall, x, port_z)
        else:
            fx.reset_pinhole(wall, x, port_z)
    wall.build()
    return wall, port_z


def _rear_parts(m, rear, sku):
    """Draw the SKU's fixed rear connectors / fans (kind, x, z) on the rear panel."""
    psu_wh, fan_wh = sku.get('psu_wh', (68, 34)), sku.get('fan_wh', (sku.get('fan_width', 44), 34))
    for kind, x, z, *dims in sku.get('rear_parts', ()):
        if kind == 'bay':  # recessed card bay (w, h), anchored by the SKU's rear_anchors
            fx.socket(rear, x, z, *dims, depth=10, kind='bay')
        elif kind == 'iec':
            fx.iec_inlet(rear, x, z)
        elif kind == 'c20':
            fx.iec_c20_inlet(rear, x, z)
        elif kind == 'term':  # wired DC feed: (screws,)
            fx.terminal_block(rear, x, z, 11.0 * dims[0] + 6, 15.0, dims[0], depth=10)
        elif kind == 'ground':
            fx.ground_stud(rear, x, z)
        elif kind == 'blank':
            fx.blank_plate(rear, x, z, *dims)
            rear.mark('bay')
        elif kind == 'lock':
            fx.socket(rear, x, z, 8.0, 4.2, depth=6)
        elif kind == 'fan':
            fx.fan_tray(rear, x, z, *fan_wh, r=sku.get('fan_r', 14.5))
        elif kind == 'psu':
            fx.psu_module(rear, x, z, *psu_wh, 2.5)
        elif kind == 'console':
            fx.rj45_console(rear, x, z)
        elif kind == 'rj45':
            fx.rj45(rear, x, z, leds=None if sku.get('hook_leds') else ('led-green', 'led-off'))
        elif kind in ('sfp', 'sfp28'):
            fx.sfp_cage(rear, x, z)
        elif kind == 'sc':
            fx.sc_apc(rear, x, z)
        elif kind == 'qsfp':
            fx.qsfp_cage(rear, x, z)
        elif kind == 'mdp':  # mini DisplayPort
            fx.socket(rear, x, z, 7.8, 4.4, depth=6)
        elif kind == 'usbc':
            fx.usb_c(rear, x, z)
        elif kind == 'slot':  # recessed card slot (w, h): OCP NIC 3.0 SFF faceplate, PCIe bracket
            fx.socket(rear, x, z, *dims, depth=sku.get('slot_depth', 10), kind='bay')
        elif kind == 'micro':
            fx.micro_usb(rear, x, z)
        elif kind == 'usb':
            fx.usb_a(rear, x, z, 13, 7)
        elif kind == 'switch':
            fx.socket(rear, x, z, 12, 8, ring='jack-plastic', depth=3)
        elif kind == 'reset':
            fx.reset_pinhole(rear, x, z)
        elif kind == 'dc':
            fx.dc_jack(rear, x, z)
        elif kind == 'coax':  # N-type / 4.3-10 bulkhead: hex flange, threaded barrel, dark bore (RC4 round 3)
            rear.mark('coax')
            if not sku.get('outdoor'):  # indoor box: no room behind the envelope, the connector sits in a well
                _rf_connector(m, rear, x, z, 0.0)
            else:
                plate = abs(x) < sku['W'] * .29 and abs(z) < sku['H'] * .30
                _rf_connector(m, rear, x, z, 4.0 if plate else 10.0, recessed=False)
        elif kind == 'aisg':  # 8-pin circular AISG: knurled coupling ring on a short barrel
            m.frustum('nickel-dark', 'nickel-dark', x, rear.y, z, 7.0, 7.0, 3.0, rear.side, n=12)
            m.frustum('nickel-dark', 'bore', x, rear.out(3.0), z, 5.6, 5.2, 4.0, rear.side, n=16)
        elif kind == 'alarm':
            fx.socket(rear, x, z, 13, 7, ring='nickel-dark', depth=5)
        elif kind == 'button':
            fx.button(rear, x, z, 2.1, dims[0] if dims else 'mode')
        elif kind == 'vga':
            fx.socket(rear, x, z, 17, 8.5, ring='nickel', depth=8)
        elif kind == 'din':  # DIN-rail channel
            fx.socket(rear, x, z, 50, 35.5, depth=6)
        else:  # 'rps': external redundant-supply DC input
            fx.socket(rear, x, z, 14, 8)


def _build_rollout(key, out):
    """Build one R1 data-driven SKU with the same merged primitive library as the pilots."""
    sku = {'hook_leds': True} | spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    if sku.get('top_radome'):
        rx, ry, hz = sku['W'] / 2, sku['L'] / 2, sku['H'] / 2
        # RC4 round 2: rounded corners (arc, not one chamfer cut) and a 3 mm bevel into a slightly smaller radome top.
        rad, bev = sku.get('chamfer', 18), 3.0
        outline = _rounded_rect(sku['W'], sku['L'], rad)
        top_ol = _rounded_rect(sku['W'] - 2 * bev, sku['L'] - 2 * bev, rad - bev)
        logo_x, logo_y, logo_w, logo_h = sku.get('round_logo', (0, 20, 70, 16))
        logo_hole = fx.rect_poly(logo_x, logo_y, logo_w, logo_h)
        m.fill('face', [top_ol, logo_hole], hz, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
        m.fill('face', [logo_hole], hz - .05, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
        for (x0, y0), (x1, y1) in zip(outline, outline[1:] + outline[:1]):
            m.face('shell', [(x0, y0, -hz), (x1, y1, -hz), (x1, y1, hz - bev), (x0, y0, hz - bev)],
                   (0, 0), Vector((y1 - y0, x0 - x1, 0)))
        for (a, b), (c, d) in zip(zip(outline, outline[1:] + outline[:1]), zip(top_ol, top_ol[1:] + top_ol[:1])):
            m.face('shell', [(a[0], a[1], hz - bev), (b[0], b[1], hz - bev), (d[0], d[1], hz), (c[0], c[1], hz)],
                   (0, 0), Vector((b[1] - a[1], a[0] - b[0], bev)))
        if sku.get('top_led'):
            lx, ly = sku['top_led']
            m.box('jack-plastic', (lx, ly, hz + .1), (7, 7, .2), skip='-z')   # stays inside the 0.5 mm height tolerance
            _top_lamp(m, 'status', lx, ly, hz + .3, 'led-green')
        for item in sku.get('hooks', ()):  # side port plate sits on the front (-y) wall
            if item['plane'] == 'top':
                m.empty(item['name'], item['x'], item['z'], hz, **item['extras'], plane='top')
            elif item['t'] != 'led':  # LED quads wait for the plate they lie on
                m.empty(item['name'], item['x'], -ry, item['z'], **item['extras'], plane='front')
        m.part = 'logo'
        m.face('logo', [(logo_x - logo_w / 2, logo_y - logo_h / 2, hz),
                        (logo_x + logo_w / 2, logo_y - logo_h / 2, hz),
                        (logo_x + logo_w / 2, logo_y + logo_h / 2, hz),
                        (logo_x - logo_w / 2, logo_y + logo_h / 2, hz)],
               lambda x, y, z: (((x - logo_x) / logo_w) + .5, (y - logo_y) / logo_h + .5),
               Vector((0, 0, 1)))
        m.part = None
        if not sku.get('jacks'):
            _ap_underside(m, sku, outline)
        else:
            m.fill('shell', [outline], -hz, -1, spec.swatch_uv('ear-white'), plane='z')
            side = fx.Panel(m, -ry + .5, -1, spec.swatch_uv('ear-white'), 2 * max(abs(x) for x, _ in sku['jacks']) + 34, max(18, sku['H'] - 10), chamfer=3)
            for x, z in sku['jacks']:
                fx.rj45(side, x, z)
            side.build()
            for item in sku.get('hooks', ()):
                if item['t'] == 'led':
                    m.led_quad(item['name'], side, item['x'], item['z'], item['w'], item['h'], item['sw'], plane='front', **item['extras'])
        objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
        fx.export(objs, out)
        return objs
    if sku.get('round'):
        rx, ry, hz = sku['W'] / 2, sku['L'] / 2, sku['H'] / 2
        seg = 128  # 64 showed visible flat-shading bands on the side wall
        ring = [(rx * math.cos(2 * math.pi * i / seg), ry * math.sin(2 * math.pi * i / seg)) for i in range(seg)]
        logo_x, logo_y, logo_w, logo_h = sku.get('round_logo', (0, 20, 70, 16))
        logo_hole = fx.rect_poly(logo_x, logo_y, logo_w, logo_h)
        # RC4 round 3: radome dome (cosine profile from the rim up to a flat crown that carries the face atlas and
        # logo), an LED ring on the crown and a mounting plate under the base. The published height is the crown.
        dome, crown = min(7.0, sku['H'] * .16), .56
        zr = hz - dome
        crown_ring = [(x * crown, y * crown) for x, y in ring]
        m.fill('face', [crown_ring, logo_hole], hz, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
        m.fill('face', [logo_hole], hz - .05, 1, lambda x, y, z: spec.uv_top(sku, x, y), plane='z')
        steps = 5
        for k in range(steps):
            t0, t1 = k / steps, (k + 1) / steps
            s0, s1 = 1 - (1 - crown) * t0, 1 - (1 - crown) * t1
            z0, z1 = zr + dome * math.sin(t0 * math.pi / 2), zr + dome * math.sin(t1 * math.pi / 2)
            for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
                m.face('shell', [(x0 * s0, y0 * s0, z0), (x1 * s0, y1 * s0, z0), (x1 * s1, y1 * s1, z1), (x0 * s1, y0 * s1, z1)],
                       (0, 0), Vector(((x0 + x1) * (1 - t0), (y0 + y1) * (1 - t0), rx * (t0 + .2))))
        led_sw = sku.get('led_ring', 'led-blue')
        r_led = min(rx, ry) * crown * .82
        for i in range(48):
            a0, a1 = 2 * math.pi * i / 48, 2 * math.pi * (i + 1) / 48
            pts = [(r_led * math.cos(a0), r_led * math.sin(a0)), (r_led * math.cos(a1), r_led * math.sin(a1)),
                   ((r_led - 2.4) * math.cos(a1), (r_led - 2.4) * math.sin(a1)), ((r_led - 2.4) * math.cos(a0), (r_led - 2.4) * math.sin(a0))]
            m.quad(led_sw, [(x, y, hz + .05) for x, y in pts], Vector((0, 0, 1)))
        port_panel, port_z = _ap_underside(m, sku, ring)
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            m.face('shell', [(x0, y0, -hz), (x1, y1, -hz), (x1, y1, zr), (x0, y0, zr)],
                   (0, 0), Vector((x0 + x1, y0 + y1, 0)))
        m.part = 'logo'
        m.face('logo', [(logo_x - logo_w / 2, logo_y - logo_h / 2, hz), (logo_x + logo_w / 2, logo_y - logo_h / 2, hz),
                        (logo_x + logo_w / 2, logo_y + logo_h / 2, hz), (logo_x - logo_w / 2, logo_y + logo_h / 2, hz)],
               lambda x, y, z: (((x - logo_x) / logo_w) + .5, (y - logo_y) / logo_h + .5), Vector((0, 0, 1)))
        m.part = None
        for item in sku.get('hooks', ()):  # round APs: anchors only (top = radios/ring, ports = underside pocket wall)
            if item['plane'] == 'top':
                m.empty(item['name'], item['x'], item['z'], hz, **item['extras'], plane='top')
            elif item['t'] == 'led':
                m.led_quad(item['name'], port_panel, item['x'], port_z + 3.99, item['w'], item['h'], item['sw'],
                           plane='bottom', **item['extras'])
            else:
                m.empty(item['name'], item['x'], port_panel.y, port_z, **item['extras'], plane='bottom')
        objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
        fx.export(objs, out)
        return objs
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    if sku.get('outdoor'):
        # The published depth includes the mounting hardware; keep the radome
        # shallow enough that the rear pole bracket still fits the envelope.
        f0 += 6
        r0 -= 12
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
        fx.usb_a(front, -59, 0, 12, 7)
        m.box('contact-gold', (-59, f0 + 3.8, -1.8), (8.5, 5.5, 1.1), skip='+y -z')
        m.box('led-green', (sku['W'] / 2 - .5, 30, -1), (1, 10, 8), skip='+x')
    populated = sku.get('populated_ports', {})
    if sku.get('top_slots'):  # desktop vent slots across the top, toward the rear (count / depth share authored)
        n, frac = sku['top_slots']
        sl, yc = sku['L'] * frac, r0 - sku['L'] * frac / 2 - 8
        for k in range(n):
            x = -sku['W'] * .34 + k * (sku['W'] * .68) / max(1, n - 1)
            m.box('cavity', (x, yc, sku['H'] / 2 + .15), (2.4, sl, .3), skip='-z')
    cards = [_card(m, front, *region[:4])[0] for region in sku.get('factory_card_regions', ())]
    bay_faces = {index: ports for index, _label, ports in sku.get('bay_faces', [])}
    for bay_index, (kind, *bay) in enumerate(sku.get('bays', [])):
        if kind == 'card' or bay_index in bay_faces:
            cards.append(_card(m, front, *bay, bay_faces.get(bay_index, ()), sku.get('bay_swatch', 'blank-plate'))[0])
    if sku.get('light_bar'):  # front status light bar in a dark bezel (stays within 0.3 mm of the front plane)
        lx, lz, lw, lh = sku['light_bar']
        m.box('jack-plastic', (lx, f0 - .1, lz), (lw + 4, .2, lh + 3), skip='+y')
        m.box('led-green', (lx, f0 - .25, lz), (lw, .1, lh), skip='+y')
    for x, z, w, depth, h, swatch in sku.get('front_protrusions', ()):
        # `L` is the published body depth; explicit protrusions may extend the
        # model to a separately published overall depth without fattening the
        # whole chassis. The box starts at the front plane and grows outward.
        m.box(swatch, (x, f0 - depth / 2, z), (w, depth, h), skip='-y')
    for x, z, w, h, swatch in sku.get('front_handles', ()):
        m.box(swatch, (x, f0 - 1.2, z), (w, 3.0, h), skip='-y')
    for name, x, y, palette in sku.get('top_lamps', ()):
        _top_lamp(m, name, x, y, sku['H'] / 2 + .1, palette)
    for x, y, length in sku.get('top_antennas', ()):
        z = sku['H'] / 2 - 1.8
        m.box('rubber', (x, y, z), (7, length, 4))
        m.box('nickel-dark', (x, y + length / 2 + 2, z - 1), (9, 5, 6))
    if sku.get('outdoor'):
        # RC4 round 3: the radome cover stops above the connector band (it used to hide the ports), which gets
        # weatherproof glands and recessed RF connectors; cooling fins flank the rear mount.
        conn = [z for pts in sku.get('ports', {}).values() for _, z in pts] + [z for _, z in sku.get('coax', ())]
        z_lo = max(-sku['H'] * .45, max(conn) + 14) if conn else -sku['H'] * .45
        z_hi = sku['H'] * .45
        if sku.get('front_fins'):  # die-cast heat-sink face: vertical fins over the whole band above the connectors
            n_f = int(sku['W'] * .88 // 10)
            for i in range(n_f):
                x = -sku['W'] * .44 + 5 + i * 10
                m.box('ear-silver', (x, f0 - 2.75, (z_lo + z_hi) / 2), (2.2, 5.5, z_hi - z_lo), skip='+y')
        else:
            m.box('ear-white', (0, f0 - 3, (z_lo + z_hi) / 2), (sku['W'] * .92, 6, z_hi - z_lo), skip='-y')
            m.box('ear-edge', (0, f0 - 6, (z_lo + z_hi) / 2), (sku['W'] * .84, .8, (z_hi - z_lo) * .91), skip='-y')
        for kind_pts in sku.get('ports', {}).values():
            for x, z in kind_pts:
                _gland(m, x, f0, z, -1)
        _fins(m, sku, r0)
        if sku.get('strand_mount'):
            m.box('rubber', (0, r0 + 10, sku['H'] * .28), (sku['W'] * .92, 4, 8), skip='-y')
            for x in (-sku['W'] * .28, sku['W'] * .28):
                m.box('ear-silver', (x, r0 + 7, sku['H'] * .28), (24, 10, 28), skip='-y')
                m.box('nickel-dark', (x, r0 + 11, sku['H'] * .28), (12, 2, 18), skip='-y')
        else:
            # Shallow two-axis pole mount inside the published installed depth:
            # backplate, slotted az/el plate, pivot washers, saddle and U-bolt.
            plate_w, plate_h = sku['W'] * .54, sku['H'] * .56
            m.box('ear-silver', (0, r0 + 2.5, 0), (plate_w, 5, plate_h), skip='-y')
            for x in (-plate_w * .36, plate_w * .36):
                m.box('drive-handle', (x, r0 + 5.5, 0), (8, 6, plate_h * .72), skip='-y')
                m.frustum('nickel-dark', 'screw', x, r0 + 8.5, 0, 8, 6.2, 1.8, 1, n=20)
            for z in (-plate_h * .30, plate_h * .30):
                m.box('ear-edge', (0, r0 + 7.5, z), (plate_w * .90, 5, 9), skip='-y')
                # U-bolt legs and bridge read as a clamp around a pole in rear view.
                for x in (-plate_w * .31, plate_w * .31):
                    m.box('nickel', (x, r0 + 10.5, z), (5, 3, 30), skip='-y')
                    m.frustum('nickel', 'screw', x, r0 + 11.7, z, 4.2, 3.0, .3, 1, n=16)
            m.box('rubber', (0, r0 + 10.8, 0), (30, 2.4, plate_h * .68), skip='-y')
            # Ground lug and braided bond strap.
            gx, gz = sku['W'] * .36, -sku['H'] * .34
            m.frustum('nickel', 'screw', gx, r0 + 7.8, gz, 6, 4, 2.0, 1, n=16)
            m.box('contact-gold', (gx - 18, r0 + 6.5, gz), (36, 2, 4), skip='-y')
        # Radome seams and a weather boot around each copper data connector.
        for x in (-sku['W'] * .28, -sku['W'] * .14, 0, sku['W'] * .14, sku['W'] * .28):
            m.box('ear-edge', (x, f0 - .7, 0), (1.1, 1.2, sku['H'] * .72), skip='-y')
        for x, z in sku.get('coax', ()):
            _rf_connector(m, front, x, z, 5.5)
    anchors = []
    for bay_index, (kind, x, z, w, h) in enumerate(sku.get('bays', [])):
        if kind == 'nim':
            front.hole(fx.rect_poly(x, z, w, h, chamfer=.8))
            anchors.append(('slot_nim0', (x, f0 + .1, z)))
        elif kind == 'pim':
            front.hole(fx.rect_poly(x, z, w, h, chamfer=.8))
            anchors.append(('slot_pim0', (x, f0 + .1, z)))
        elif kind != 'card' and bay_index not in bay_faces:
            fx.blank_plate(front, x, z, w, h, 2.5, sw='ear-silver' if kind == 'hdd' else 'blank-plate')
    for slot_id, x, z, w, h in sku.get('module_slots', []):
        base_w, base_h = sku.get('module_bases', {}).get(slot_id, sku.get('module_base', (w, h)))
        anchors.append((f'slot_{slot_id}', (x, f0 + .1, z), (w / base_w, 1, h / base_h)))
        card_face = sku.get('card_faces', {}).get(slot_id)
        if not card_face:
            front.hole(fx.rect_poly(x, z, w, h, chamfer=.6))
            for rail_z in (z - h / 2 + 2, z + h / 2 - 2):
                m.box('nickel-dark', (x, f0 + 2.8, rail_z), (w - 2, 5.6, 2), skip='+y')
            continue
        card, placed = _card(m, front, x, z, w, h, card_face[1], sku.get('card_face_swatches', {}).get(slot_id, sku.get('card_face_swatch', 'blank-plate')),
                             sku.get('card_handle_swatch', 'psu-handle'))
        cards.append(card)
        for (_kind, px, pz), entry in zip(placed, sku.get('card_hooks', {}).get(slot_id, ())):
            if entry is None:  # drawn but not a pack interface (e.g. the central card's service RJ45s)
                continue
            ordinal, ifname, conn, pack_type = entry
            pid = f'{ordinal:03d}'
            m.empty(f'port_{pid}', px, card.y, pz, plane='front', type=conn, pack_type=pack_type, ordinal=ordinal, ifname=ifname, slot=f'slot_{slot_id}')
            m.led_quad(f'led_p{pid}_link', card, px, pz + 6.0, 1.6, .9, 'led-off', plane='front', port=f'port_{pid}', scheme='sfp-1led')
    _ports(front, sku.get('ports', {}), populated, cards)
    _ports(rear, sku.get('rear_ports', {}), populated)
    _extras(front, sku.get('extras', ()))
    for card in cards:
        card.build()
    for kind, x, z, w, h in sku.get('front_frus_list', ()):
        fx.socket(front, x, z, w, h, depth=sku.get('bay_depth', 14))
        index = sum(1 for a in anchors if a[0].startswith(f'{kind}_bay_')) + 1
        anchors.append((f'{kind}_bay_{index}', (x, f0, z)))
    frus = sku.get('rear_frus', {})
    psu_wh, fan_wh = sku.get('psu_wh', (68, 34)), sku.get('fan_wh', (sku.get('fan_width', 44), 34))
    for i, bay in enumerate(frus.get('psu', []), 1):
        x, z = bay if isinstance(bay, tuple) else (bay, 0)
        if sku.get('bay_depth'):  # recessed bay so an unloaded FRU slot reads as a bay, not a see-through hole
            fx.socket(rear, x, z, *psu_wh, depth=sku['bay_depth'], kind='bay')
        else:
            rear.hole(fx.rect_poly(x, z, *psu_wh))
            rear.mark('bay')
        anchors.append((f'psu_bay_{i}', (x, r0, z)))
    for i, bay in enumerate(frus.get('fan', []), 1):
        x, z = bay if isinstance(bay, tuple) else (bay, 0)
        if sku.get('bay_depth'):
            fx.socket(rear, x, z, *fan_wh, depth=sku['bay_depth'], kind='bay')
        else:
            rear.hole(fx.rect_poly(x, z, *fan_wh))
            rear.mark('bay')
        anchors.append((f'fan_bay_{i}', (x, r0, z)))
    _rear_parts(m, rear, sku)
    if sku.get('screws', True):
        for x in (-sku['W'] / 2 + 10, sku['W'] / 2 - 10):
            fx.screw(front, x, sku['H'] / 2 - 6, r=1.25)
            fx.screw(front, x, -sku['H'] / 2 + 6, r=1.25)
    anchors += [(name, (x, r0, z)) for name, x, z in sku.get('rear_anchors', ())]
    _emit_hooks(m, sku, front, rear)
    return _finish(m, sku, front, rear, out, anchors=anchors)


def build_asr9006(out):
    """ASR 9006: Cisco Figure 19 slot order, bottom RSPs, LC0 with 24 SFP+,
    and the two fan trays / four-module power shelf measured from the overview."""
    sku = spec.asr9006()
    m = fx.Model(sku['prefix'], sku)
    # Recess the card plane by the 3 mm SFP face protrusion so the installed
    # line card, not a disconnected connector, sets the published 559 mm extent.
    f0, r0 = -sku['L'] / 2 + 3.0, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, spec.SKINS['cisco']['ear'])
    anchors = []
    for kind, cx, cz, _name in sku['cards']:
        for z in (cz - 15, cz + 15):
            m.box('nickel-dark', (cx, f0 + 2.8, z), (380, 5.6, 2), skip='+y')
        if kind in ('lc24', 'rsp'):
            for edge_x in (-188, 188):
                m.box('drive-handle', (edge_x, f0 - .8, cz), (3.0, 2.0, 20), skip='-y')
            fx.led(fx.Plane(m, f0 - .3, -1), 181, cz + 10, 'led-green', r=.9, proud=.2)
    for x, z in sku['line_ports']:
        fx.sfp_cage(front, x, z, populated='lc')
    for points in sku['rsp_ports'].values():
        for x, z in points:
            fx.rj45(front, x, z)
    for i, x in enumerate((-119.0, 6.0), 1):
        fx.fan_tray(front, x, 161, 130, 82, 34.0, blades=7)
    for i, x in enumerate((-165.0, -55.0, 55.0, 165.0), 1):
        fx.psu_module(front, x, -198, 100, 30, 2.5)
    envelopes = {
        **{f'slot_lc{i}': (380.0, 34.0, 90.0) for i in range(4)},
        **{f'slot_rsp{i}': (380.0, 34.0, 90.0) for i in range(2)},
        **{f'psu_bay_{i}': (100.0, 30.0, 2.5) for i in range(1, 5)},
        **{f'fan_bay_{i}': (130.0, 82.0, 34.0) for i in range(1, 3)},
    }
    anchors += [
        (name, (x, f0 + .1, z),
         dict(zip(('w_mm', 'h_mm', 'depth_mm'), envelopes[name]), plane='front'))
        for name, x, z in sku.get('front_anchors', ())
    ]
    fx.logo(front, sku)
    fx.case_screws(rear, sku['W'], sku['H'])
    for p in (front, rear):
        p.build()
    _emit_hooks(m, sku, front, rear)
    objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
    for anchor_spec in anchors:
        name, location, *metadata = anchor_spec
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector(location) * .001
        if metadata and not isinstance(metadata[0], dict):
            anchor.scale = Vector(metadata.pop(0))
        if metadata:
            for key, value in metadata[0].items():
                anchor[key] = value
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)
    return objs


def build_stacked_olt(key, out):
    """MA5800 X7/X2 shelf using the measured horizontal card-row layout.

    PON and uplink ports are hosted on the declared default boards, so their
    hooks sit on those board faces rather than inventing fixed chassis ports.
    """
    sku = spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2 + 1.7, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    if sku['W'] < 480:
        _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])
    anchors = []
    for slot_id, x, z, w, h in sku['module_slots']:
        front.hole(fx.rect_poly(x, z, w, h, chamfer=.6))
        m.box('blank-plate', (x, f0 + 2.1, z), (w - 2.0, 1.2, h - 2.0), skip='-y')
        for edge_x in (x - w / 2 + 4.0, x + w / 2 - 4.0):
            m.box('drive-handle', (edge_x, f0 - .7, z), (2.8, 2.0, h * .58), skip='-y')
        base_w, base_h = sku.get('module_bases', {}).get(
            slot_id, sku.get('module_base', (w, h)))
        anchors.append((
            f'slot_{slot_id}', (x, f0 + .1, z),
            (w / base_w, 1, h / base_h),
            {'w_mm': w, 'h_mm': h, 'depth_mm': 120.0, 'plane': 'front'},
        ))
    if sku['W'] > 400 and len(sku['module_slots']) > 4:
        # Horizontal card guides between the slot rows plus ejector latch caps on each board (RC21 R19-02).
        zs = sorted((z for _, _, z, _, _ in sku['module_slots']), reverse=True)
        for hi, lo in zip(zs, zs[1:]):
            m.box('nickel', (0, f0 + .6, (hi + lo) / 2), (sku['W'] - 12.0, 1.4, 1.1), skip='-y')
        for slot_id, x, z, w, h in sku['module_slots']:
            for edge_x in (x - w / 2 + 1.0, x + w / 2 - 1.0):
                m.box('nickel', (edge_x, f0 - .9, z), (5.0, 1.6, h * .8), skip='-y')
        # Right side: fan tray vents and the two H901PILA DC power-board plates, per the evidence table.
        top, bot = zs[0] + 11.0, zs[-1] - 11.0
        for i in range(5):
            m.box('cavity', (190.0, f0 + .4, top - 4.0 - i * 3.0), (28.0, .5, 1.2), skip='-y')
        for dx in (-16.0, 16.0):
            m.box('nickel', (190.0 + dx, f0 + .4, bot + 4.0), (24.0, .6, 5.0), skip='-y')
    # Port cages sit on the default boards, i.e. inside the slot holes above. Cutting them into the (built) face plate
    # made nested overlapping holes that the tessellator filled solid, and a deep cavity would end on the blank board
    # plate; so draw them proud on an unbuilt panel with a shallow cavity that stays in front of that plate (RC18 F-06).
    cage_panel = fx.Panel(m, f0, -1, lambda x, y, z: (0, 0), sku['W'], sku['H'], outset=1.8)
    for kind, x, z in sku.get('port_draws', ()):
        fx.sfp_cage(cage_panel, x, z, depth=1.0, lite=True)
    for i, (x, z) in enumerate(sku.get('rear_frus', {}).get('psu', ()), 1):
        w, h = sku.get('psu_wh', (48, 34))
        rear.hole(fx.rect_poly(x, z, w, h))
        rear.mark('bay')
        anchors.append((f'psu_bay_{i}', (x, r0, z),
                        {'w_mm': w, 'h_mm': h, 'depth_mm': 120.0, 'plane': 'rear'}))
    for i, (x, z) in enumerate(sku.get('rear_frus', {}).get('fan', ()), 1):
        w, h = sku.get('fan_wh', (70, 34))
        rear.hole(fx.rect_poly(x, z, w, h))
        rear.mark('bay')
        anchors.append((f'fan_bay_{i}', (x, r0, z),
                        {'w_mm': w, 'h_mm': h, 'depth_mm': 11.0, 'plane': 'rear'}))
    _extras(front, sku.get('extras', ()))
    fx.case_screws(rear, sku['W'], sku['H'])
    for panel in (front, rear):
        panel.build()
    _emit_hooks(m, sku, front, rear)
    objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
    for anchor_spec in anchors:
        name, location, *metadata = anchor_spec
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector(location) * .001
        if metadata and not isinstance(metadata[0], dict):
            anchor.scale = Vector(metadata.pop(0))
        if metadata:
            for key, value in metadata[0].items():
                anchor[key] = value
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)
    return objs


def _rf_connector(m, p, x, z, protrude, recessed=True):
    """N-type style RF bulkhead on plane `p`: optional recessed well, hex flange, threaded barrel and dark bore with a
    white dielectric pin, standing at most `protrude` mm out of the plane (envelope-safe)."""
    if recessed:
        fx.pit(p, fx.circle_poly(x, z, 9.5, 20), 5.0)
        base = p.inn(5.0)
        reach = protrude + 5.0
    else:
        base, reach = p.y, protrude
    nut = min(3.5, reach * .35)
    m.frustum('nickel', 'nickel', x, base, z, 10.0, 10.0, nut, p.side, n=6)
    top = base + p.side * nut
    m.frustum('nickel', 'bore', x, top, z, 7.9, 7.6, reach - nut, p.side, n=20)
    m.frustum('jack-plastic', 'ear-white', x, top + p.side * (reach - nut), z, 2.6, 2.4, .05, p.side, n=10)


def _ring(m, sw, x, y0, z, r_in, r_out, h, side, n=6):
    """Open ring (hex nut / gland body) standing `h` out of plane y0: top annulus plus inner and outer walls."""
    y1 = y0 + side * h
    pts = [(math.cos(2 * math.pi * i / n + math.pi / n), math.sin(2 * math.pi * i / n + math.pi / n)) for i in range(n)]
    for (c0, s0), (c1, s1) in zip(pts, pts[1:] + pts[:1]):
        m.quad(sw, [(x + r_in * c0, y1, z + r_in * s0), (x + r_in * c1, y1, z + r_in * s1),
                    (x + r_out * c1, y1, z + r_out * s1), (x + r_out * c0, y1, z + r_out * s0)], Vector((0, side, 0)))
        for r, sign in ((r_out, 1), (r_in, -1)):
            m.quad(sw, [(x + r * c0, y0, z + r * s0), (x + r * c1, y0, z + r * s1),
                        (x + r * c1, y1, z + r * s1), (x + r * c0, y1, z + r * s0)],
                   Vector((sign * (c0 + c1), 0, sign * (s0 + s1))))


def _gland(m, x, f0, z, side):
    """Weatherproof cable gland around a data connector on the outdoor front plane: hex body and sealing collar,
    both open so the connector stays visible."""
    _ring(m, 'rubber', x, f0, z, 8.8, 12.0, 2.5, side, n=6)
    _ring(m, 'rubber', x, f0 + side * 2.5, z, 8.8, 10.2, 2.8, side, n=16)


def _fins(m, sku, r0):
    """Vertical cooling fins on the rear face, left and right of the pole-mount plate (8 mm deep, inside the envelope)."""
    W, H = sku['W'], sku['H']
    x0, x1 = W * .31, W / 2 - sku.get('chamfer', 10) - 2
    n = int((x1 - x0) // 9)
    for i in range(max(0, n)):
        for sx in (-1, 1):
            m.box('ear-silver', (sx * (x0 + 4 + i * 9), r0 + 4, 0), (2.2, 8, H * .72), skip='-y')


def _rollout(key):
    return lambda out: _build_rollout(key, out)


def _rounded_rect(w, l, r, n=6):
    """Rectangle (x, y) with arc corners of radius r, `n` segments per corner, counter-clockwise."""
    pts = []
    for cx, cy, a0 in ((w / 2 - r, -l / 2 + r, -90), (w / 2 - r, l / 2 - r, 0), (-w / 2 + r, l / 2 - r, 90), (-w / 2 + r, -l / 2 + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _build_server(key, out):
    sku = {'hook_leds': True} | spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    if sku['W'] < 480:
        _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])
    _extras(front, sku['extras'])
    for _, x, z, w, h, _label in sku['bays']:
        front.hole(fx.rect_poly(x, z, w, h, chamfer=.45))
        # The carrier face sits behind the chassis plane, preserving the exact
        # published depth while making the recess and caddy thickness visible.
        m.box('cavity-wall', (x, f0 + 2.1, z), (w - .8, 4.0, h - .8), skip='-y')
        m.box('drive-caddy', (x, f0 + .7, z), (w - 2.2, 1.2, h - 2.2), skip='-y')
        for side_x in (x - w / 2 + 1.3, x + w / 2 - 1.3):
            m.box('nickel-dark', (side_x, f0 + .45, z), (1.2, .7, h - 2.4), skip='-y')
        latch_x = x + w / 2 - max(3.0, w * .12)
        m.box(sku.get('bay_latch', 'drive-latch'), (latch_x, f0 + .28, z), (max(3.5, w * .14), .45, h * .66), skip='-y')
        if sku.get('bay_tab'):  # coloured release tab along the top edge of every bay (official Lenovo front)
            m.box(sku['bay_tab'], (x, f0 + .22, z + h / 2 - 2.4), (w - 2.0, .5, 2.4), skip='-y')
        m.box('drive-handle', (x - w * .06, f0 + .25, z - h * .31), (w * .66, .4, 2.3), skip='-y')
        m.box('sticker', (x - w * .18, f0 + .24, z + h * .29), (w * .28, .35, 2.2), skip='-y')
        if sku.get('bay_perf'):  # perforated carrier face: two columns of vent slots (official SR650 caddy)
            for col in (-.2, .2):
                for k in range(int(h / 5.0) - 2):
                    m.box('card-slot', (x + col * w, f0 + .15, z - h / 2 + 8 + k * 4.2), (w * .22, .3, 1.6), skip='-y')
        led_x = x + w / 2 - 2.7
        m.box('led-green', (led_x, f0 + .20, z + h * .30), (1.2, .3, 1.2), skip='-y')
        m.box('led-off', (led_x, f0 + .20, z + h * .17), (1.2, .3, 1.2), skip='-y')
    anchors = []
    for i, bay in enumerate(sku['rear_frus'].get('psu', ()), 1):
        x, z = bay if isinstance(bay, tuple) else (bay, 0)
        rear.hole(fx.rect_poly(x, z, *sku['psu_wh']))
        rear.mark('bay')
        anchors.append((f'psu_bay_{i}', (x, r0, z)))
    for slot_id, x, z, w, h in sku.get('rear_slots', ()):
        if sku.get('slot_depth'):  # recessed so an empty slot reads as a bay
            fx.socket(rear, x, z, w, h, depth=sku['slot_depth'], kind='bay')
        else:
            rear.hole(fx.rect_poly(x, z, w, h, chamfer=.6))
            rear.mark('bay')
        anchors.append((f'slot_{slot_id}', (x, r0, z)))
    _rear_parts(m, rear, sku)
    for x in (-sku['W'] / 2 + 10, sku['W'] / 2 - 10):
        fx.screw(front, x, sku['H'] / 2 - 6, r=1.25)
        fx.screw(front, x, -sku['H'] / 2 + 6, r=1.25)
    _emit_hooks(m, sku, front, rear)
    return _finish(m, sku, front, rear, out, anchors=anchors)


def _server(key):
    return lambda out: _build_server(key, out)


# ─── PWR-1 power equipment ───────────────────────────────────────────────────
def _pwr_parts(m, p, parts, y_anchor, anchors):
    """Turn a spec's (kind, x, z, ...) parts into geometry on panel `p`; module bays register `slot_<id>` anchors."""
    for kind, *a in parts:
        if kind in ('c13', 'c19'):
            fx.iec_outlet(p, a[0], a[1], kind)
        elif kind in ('c13l', 'cxl'):
            fx.iec_outlet(p, a[0], a[1], 'c13' if kind == 'c13l' else 'c19', lock=True)
        elif kind == 'n520':
            fx.nema_outlet(p, a[0], a[1], '5-20')
        elif kind == 'n515':
            fx.nema_outlet(p, a[0], a[1], '5-15')
        elif kind == 'l530':
            fx.nema_outlet(p, a[0], a[1], 'l5-30')
        elif kind == 'c20':
            fx.iec_c20_inlet(p, a[0], a[1])
        elif kind == 'brk':
            fx.breaker(p, *a)
        elif kind == 'redbrk':
            x, z, w, h = a
            fx.breaker(p, x, z, w, h)
            m.frustum('led-red', 'led-red', x, p.inn(.45), z, min(w, h) * .23,
                      min(w, h) * .20, .45, p.side, n=14)
        elif kind == 'term':
            fx.terminal_block(p, *a)
        elif kind == 'boot':
            fx.cord_boot(p, *a)
        elif kind == 'lcd':
            x, z, w, h, *_ = a
            fx.lcm(p, x, z, w, h)
        elif kind == 'btn':
            fx.button(p, *a)
        elif kind == 'led':
            # a UPS has on line / on battery / alarm / bypass, in this (authored) order; elsewhere the lamp only says "on"
            had = sum(1 for n, _, _ in m.empties if n.startswith('led_sys_'))
            name = ('sys', 'batt', 'alm', 'bypass')[had] if len([1 for part in parts if part[0] == 'led']) == 4 else None
            if name:
                m.led_quad(f'led_sys_{name}', fx.Plane(m, p.inn(.05), p.side), a[0], a[1], 1.9, 1.9, 'led-off', palette=('led-green', 'led-amber', 'led-red', 'led-amber')[had])
            else:
                m.led_quad(f'led_sys_lamp{had + 1}', fx.Plane(m, p.inn(.05), p.side), a[0], a[1], 1.9, 1.9, 'led-off', palette=a[2] if len(a) > 2 else 'led-green')
        elif kind == 'screw':
            fx.screw(p, a[0], a[1], r=1.8)
        elif kind == 'rj45':
            fx.rj45(p, a[0], a[1], leds=('led-green', 'led-off'))
        elif kind == 'sock':
            fx.socket(p, a[0], a[1], a[2], a[3], depth=8.0)
        elif kind == 'redsock':
            # Anderson-style EBM connector cue used by Eaton's rear panels.
            # The inventory is verified; the red housing makes it visually
            # distinct from communications sockets without copying artwork.
            fx.socket(p, a[0], a[1], a[2], a[3], ring='led-red', depth=9.0)
        elif kind == 'bay':
            slot_id, x, z, w, h, depth = a
            fx.pit(p, fx.rect_poly(x, z, w, h, chamfer=.6), depth)
            for rail_z in (z - h / 2 + 2, z + h / 2 - 2):
                m.box('nickel-dark', (x, p.inn(2.8), rail_z), (w - 2, 5.6, 2), skip=p.back)
            anchors.append((f'slot_{slot_id}', (x, y_anchor, z)))
        elif kind == 'fan':
            fx.fan_tray(p, *a)
        elif kind == 'ventslots':
            fx.vent_slots(p, *a)
        elif kind == 'anchor':
            anchors.append((f'slot_{a[0]}', (a[1], y_anchor, a[2])))


def _boot_z(m, r_top, r_end, length, z_top, n=20):
    """Fixed power-cord boot below a 0U PDU: rubber frustum along -Z that stays inside the published length."""
    ring = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
    for i in range(n):
        (c0, s0), (c1, s1) = ring[i], ring[(i + 1) % n]
        m.quad('rubber', [(r_top * c0, r_top * s0, z_top), (r_top * c1, r_top * s1, z_top),
                          (r_end * c1, r_end * s1, z_top - length), (r_end * c0, r_end * s0, z_top - length)],
               Vector((c0 + c1, s0 + s1, 0)))
    m.face('detail', [(r_end * c, r_end * s, z_top - length) for c, s in ring], spec.swatch_uv('rubber'), Vector((0, 0, -1)))


def _build_power(key, out):
    sku = spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    if sku['ears']:
        _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])
    anchors = []
    _pwr_parts(m, front, sku['fparts'], f0 + .1, anchors)
    _pwr_parts(m, rear, sku['rparts'], r0, anchors)
    if sku.get('ebm'):  # external battery modules stack below the UPS, one module height apart
        ru_ups, ru_ebm, count = sku['ebm']
        anchors += [(f'slot_ebm{k}', (0, f0 + .1, -44.45 * (ru_ups / 2 + ru_ebm * (k - .5)))) for k in range(1, count + 1)]
    if sku.get('boot'):
        r_top, r_end = sku['boot']
        _boot_z(m, r_top, r_end, 2 * sku['shift_z'], -sku['H'] / 2)
    _emit_hooks(m, sku, front, rear)
    return _finish(m, sku, front, rear, out, anchors=anchors, shift_z=sku.get('shift_z', 0.0))


def _power(key):
    return lambda out: _build_power(key, out)


def _louvres(m, p, x0, x1, zc, h, n, slat='shell', depth=9.0, tilt=6.0):
    """Real louvre band on plane `p`: `n` slots cut through the plate, each with an angled blade (top edge `tilt` mm
    inside, bottom edge on the plate), side walls and a dark back. Returns the slot holes for the plate fill."""
    holes, pitch = [], h / n
    for k in range(n):
        zt = zc + h / 2 - k * pitch
        zb = zt - pitch * .72
        holes.append(fx.ccw([(x0, zb), (x1, zb), (x1, zt), (x0, zt)]))
        top, back = p.inn(tilt), p.inn(depth)
        blade = [(x0, top, zt), (x1, top, zt), (x1, p.y, zb), (x0, p.y, zb)]
        want = Vector((0, p.side, 0)) + Vector((0, 0, 1))
        if slat == 'shell':
            m.face('shell', blade, (0, 0), want)
            m.face('shell', [(x0, p.y, zt), (x1, p.y, zt), (x1, top, zt), (x0, top, zt)], (0, 0), Vector((0, 0, -1)))
        else:
            m.quad(slat, blade, want)
        for x, nx in ((x0, 1), (x1, -1)):
            m.quad('cavity-wall', [(x, p.y, zb), (x, back, zb), (x, back, zt), (x, p.y, zt)], Vector((nx, 0, 0)))
        m.fill('detail', [holes[-1]], back, p.side, 'cavity')
    return holes


def _shell_quads(m, pts_list):
    for pts, normal in pts_list:
        m.face('shell', pts, (0, 0), Vector(normal))


def build_cabinet(key, out):
    """Floor UPS cabinet (RC4 round 2): chamfered body on a recessed plinth, header with logo / LCD in a raised bezel,
    a door recessed into the frame with hinge knuckles, a pull handle and angled-slat louvres, and a louvred rear.
    The W x H x L envelope is the pack (V) figure; door, louvre, hinge, handle and plinth sizes are authored cues."""
    sku = spec.SKUS[key]()
    cab = sku['cabinet']
    W, H, L = sku['W'], sku['H'], sku['L']
    m = fx.Model(sku['prefix'], sku)
    b, P = 10.0, cab['plinth']                       # edge chamfer, plinth height
    hx, ztop, zb = W / 2, H / 2, -H / 2 + P
    # front face sits just behind the envelope by what stands proud of it (LCD bezel 3 mm, else the 1.2 mm status LEDs)
    yF, yR = -L / 2 + (3.0 if cab.get('lcd') else 1.2), L / 2
    x0, x1, z1 = -hx + b, hx - b, ztop - b
    quads = []
    for y, s in ((yF, -1), (yR, 1)):                 # front/rear chamfer ring (sides + top), corners closed
        yi = y - s * b
        quads += [([(x0, y, zb), (x0, y, z1), (-hx, yi, z1), (-hx, yi, zb)], (-1, s, 0)),
                  ([(x1, y, zb), (hx, yi, zb), (hx, yi, z1), (x1, y, z1)], (1, s, 0)),
                  ([(x0, y, z1), (x1, y, z1), (x1, yi, ztop), (x0, yi, ztop)], (0, s, 1)),
                  ([(x0, y, z1), (-hx, yi, z1), (-hx, yi, ztop)], (-1, s, 1)), ([(x0, y, z1), (-hx, yi, ztop), (x0, yi, ztop)], (-1, s, 1)),
                  ([(x1, y, z1), (hx, yi, ztop), (hx, yi, z1)], (1, s, 1)), ([(x1, y, z1), (x1, yi, ztop), (hx, yi, ztop)], (1, s, 1)),
                  ([(x0, y, zb), (x1, y, zb), (hx, yi, zb), (-hx, yi, zb)], (0, 0, -1))]
    yf, yr = yF + b, yR - b
    quads += [([(-hx, yf, zb), (-hx, yr, zb), (-hx, yr, ztop), (-hx, yf, ztop)], (-1, 0, 0)),
              ([(hx, yf, zb), (hx, yf, ztop), (hx, yr, ztop), (hx, yr, zb)], (1, 0, 0)),
              ([(-hx, yf, ztop), (-hx, yr, ztop), (hx, yr, ztop), (hx, yf, ztop)], (0, 0, 1)),
              ([(-hx, yf, zb), (hx, yf, zb), (hx, yr, zb), (-hx, yr, zb)], (0, 0, -1))]
    _shell_quads(m, quads)
    # plinth / kick plate, recessed 22 mm on every side
    m.box('ear-black', (0, 0, -H / 2 + P / 2), (W - 44, L - 50, P), skip='+z')

    front = fx.Panel(m, yF, -1, lambda x, y, z: spec.uv_front(sku, x, z), W - 2 * b, H)
    outline = [(x0, zb), (x1, zb), (x1, z1), (x0, z1)]
    dx0, dx1, dz0, dz1 = x0 + 22, x1 - 22, zb + 22, cab['door_top']
    door = front.hole([(dx0, dz0), (dx1, dz0), (dx1, dz1), (dx0, dz1)])
    yD = yF + 14.0                                   # door face recessed into the frame
    m.wall('psu-body', door, yF, yD, inward=True)
    door_p = fx.Plane(m, yD, -1)
    holes = []
    for zc, h, n in cab['louvres']:
        holes += _louvres(m, door_p, dx0 + 40, dx1 - 40, zc, h, n)
    m.fill('shell', [fx.ccw([(dx0, dz0), (dx1, dz0), (dx1, dz1), (dx0, dz1)])] + holes, yD, -1, (0, 0))
    for zc in (dz0 + 90, (dz0 + dz1) / 2, dz1 - 90):  # hinge knuckles on the left door edge
        m.box('nickel', (dx0 + 5, yD - 5, zc), (7, 10, 46), skip='+y')
    hz = (dz0 + dz1) / 2
    m.box('psu-handle', (dx1 - 34, yD - 8, hz), (14, 9, 170), skip='+y')
    for dzh in (-78, 78):
        m.box('nickel-dark', (dx1 - 34, yD - 2, hz + dzh), (18, 4, 18), skip='+y')
    m.box('screw', (dx1 - 34, yD - 1, hz - 110), (10, 2, 10), skip='+y')   # key lock
    lcd = cab.get('lcd')
    if lcd:
        _, lx, lz, lw, lh, *_ = lcd
        fx.lcm(front, lx, lz, lw, lh)
        bw, bh, t = lw + 18, lh + 18, 9.0              # raised bezel frame standing 3 mm proud of the header
        for c, sz in (((lx, yF - 1.5, lz + bh / 2 - t / 2), (bw, 3, t)), ((lx, yF - 1.5, lz - bh / 2 + t / 2), (bw, 3, t)),
                      ((lx - bw / 2 + t / 2, yF - 1.5, lz), (t, 3, bh - 2 * t)), ((lx + bw / 2 - t / 2, yF - 1.5, lz), (t, 3, bh - 2 * t))):
            m.box('jack-plastic', c, sz, skip='+y')
        led_x, led_z = lx + lw / 2 + 24, lz + 14
    else:
        led_x, led_z = x1 - 60, (dz1 + z1) / 2
    for i, sw in enumerate(('led-green', 'led-amber')):  # normal / alarm indicators in the header (authored cue)
        m.frustum('jack-plastic', sw, led_x, yF, led_z - 28 * i, 3.2, 2.6, 1.2, -1, n=14)
    fx.logo(front, sku)
    m.fill('face', [fx.ccw(outline)] + front.holes, yF, -1, front.uv)

    rear = fx.Panel(m, yR, 1, lambda x, y, z: spec.uv_rear(sku, x, z), W - 2 * b, H)
    rh = []
    for zc, h, n in cab['rear_louvres']:
        rh += _louvres(m, rear, x0 + 60, x1 - 60, zc, h, n, slat='nickel-dark')
    m.fill('face', [fx.ccw(outline)] + rh, yR, 1, rear.uv)
    objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
    for name, x, z in cab.get('anchors', ()):
        anchor = bpy.data.objects.new(name, None)
        anchor.empty_display_type = 'PLAIN_AXES'
        anchor.location = Vector((x, -L / 2 + .1, z)) * .001
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)
    return objs




def _netsure_distribution(m, y0):
    """Breakers, neutral bar and positive bar inside a NetSure 7100, `y0` = the front plane. Cables enter the breakers and the clamps
    from above. Breaker outline: CBI QY, 13 mm (97.2 x 69.8 mm); the place of each part in depth is an authored cue."""
    n = spec.NETSURE
    at = lambda d: y0 + d
    top, height = n['top'], 97.2
    mid = top - height / 2
    m.box('nickel', (0, at(82), mid), (434, 7, 35), skip='+y')                          # DIN rail
    m.box('nickel', (0, at(46), top - height - 19), (430, 4, 16))                       # feeding bar
    for i in range(n['n']):
        x = n['x0'] - n['pitch'] * i
        m.box('button', (x, at(49.5), mid), (12.6, 57, 45), skip='+y')                  # escutcheon
        for s in (-1, 1):
            z = mid + s * (height / 2 + 22.5) / 2
            m.box('button', (x, at(58), z), (12.6, 40, height / 2 - 22.5), skip='+y')   # shoulders with a terminal each
            m.frustum('screw', 'screw', x, at(38), z + s * 4, 3.0, 2.8, .5, -1, n=10)
            m.box('screw-slot', (x, at(37.4), z + s * 4), (4.4, .1, .8), skip='+y')
        m.box('psu-label', (x, at(20.9), mid - 14), (9, .2, 9), skip='+y')              # rating label
        m.box('cavity', (x, at(20.95), mid + 3), (7.0, .1, 14), skip='+y')              # slot of the handle, which the app puts in (mcb-lever)
        m.box('nickel', (x, at(n['mouth']), top + .1), (9.4, 11, .3), skip='-z')        # cage of the top terminal, open upwards
        m.box('cavity', (x, at(n['mouth']), top + .3), (7.6, 8.6, .15), skip='-z')
        m.box('pull-orange', (x, at(52), top - height - 9), (4.6, 4.6, 19), skip='+z')  # supply lead from the feeding bar
    for i in range(n['n'] - 1):                                                         # neutral bar: a clamp beside every breaker
        x = n['x0'] - n['pitch'] * (i + .5)
        m.box('nickel', (x, at(n['clamp']), top - 8), (11.4, 14, 16), skip='-z')
        m.box('cavity', (x, at(n['clamp']), top + .1), (7.6, 8.6, .15), skip='-z')
        m.frustum('screw', 'screw', x, at(n['clamp'] - 7), top - 9, 3.0, 2.8, .5, -1, n=10)
    m.box('nickel', (0, at(n['stud']), top - 2), (430, 28, 4))                          # positive bar behind it, bolted
    m.box('nickel-dark', (0, at(118), top - 12), (430, 22, 5))
    for s in (-1, 1):
        m.box('jack-plastic', (s * 212, at(130), 10), (6, 40, 120))


def build_vertiv_netsure7100(out):
    """NetSure 7100 Standard with its distribution drawn behind the front cover. The cover is a set of meshes of its own (`cover_*`,
    hinge line `cover_hinge`): the app hangs it on its lower edge, where the manual's figures show it let down."""
    sku = spec.vertiv_netsure7100()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2 + 2.6, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, 'ear-silver')
    anchors = []
    _pwr_parts(m, front, sku['fparts'], f0 + .1, anchors)
    z0, x0, xr, zt = spec.NETSURE['cover_z'] + 1.2, -122.0, 215.0, 106.0
    depth = 428.0
    hole = front.hole(fx.ccw([(-xr, z0), (xr, z0), (xr, zt), (-xr, zt)]))
    m.wall('nickel', hole, front.y, front.inn(depth), inward=True)
    m.fill('detail', [hole], front.inn(depth), front.side, spec.swatch_uv('nickel-dark'))
    # NCU in its corner: network and USB jack at the left, display, four keys at the right (figure of the NCU in the manual)
    ncu = fx.Panel(m, f0, -1, spec.swatch_uv('psu-body'), 90.0, 43.0, skirt=1.8, chamfer=.6)
    ncu.outer = [(x - 168.5, z - 43.0) for x, z in ncu.outer]
    m.box('psu-body', (-168.5, f0 + 76.8, -43), (90, 150, 43), skip='-y')
    fx.rj45(ncu, -204, -36)
    fx.usb_a(ncu, -204, -53)
    for i, sw in enumerate(('led-green', 'led-off', 'led-off')):
        fx.led(ncu, -178 + 9 * i, -26, sw)
    fx.lcm(ncu, -169, -46, 44, 31)
    for z, action in ((-30, 'esc'), (-38.5, 'up'), (-47, 'down'), (-55.5, 'ok')):
        fx.button(ncu, -135, z, 2.6, action)
    m.fill('detail', [ncu.outer] + ncu.holes, ncu.y, ncu.side, spec.swatch_uv('psu-body'))
    _netsure_distribution(m, f0)
    # rear: cables leave below the top cover through a foam strip, air through the perforated back
    slot = fx.pit(rear, fx.rect_poly(0, 90, 424, 36, chamfer=1.0), 5.0)
    m.fill('detail', [slot], rear.inn(1.2), rear.side, spec.swatch_uv('rubber'))
    for x in (-150, -50, 50, 150):
        fx.vent_slots(rear, x, 20, 84, 60, 9, 5.0)
        fx.vent_slots(rear, x, -86, 84, 34, 5, 5.0)
    # cover: one folded plate, two bands of slots
    y = -sku['L'] / 2 + .4
    lid = [(x0 - 1, z0 - .8), (xr + 3, z0 - .8), (xr + 3, zt + 2), (-xr - 3, zt + 2), (-xr - 3, -20.8), (x0 - 1, -20.8)]
    slots = [fx.stadium_poly(x, z, 21, 5.4) for z in (95, 86, 77) for x in (-190 + 25.4 * i for i in range(16))]
    slots += [fx.stadium_poly(x, z, 18, 5.0) for z in (-29, -38, -47, -56) for x in (-104 + 22.2 * i for i in range(14))]
    slots = [fx.ccw(s) for s in slots]
    badge = fx.rect_poly(-203 + 9 * spec.SKINS['vertiv']['logo_aspect'] / 2, 50, 9 * spec.SKINS['vertiv']['logo_aspect'] + 6, 15, chamfer=1)
    m.part = 'cover_face'
    m.fill('face', [fx.ccw(lid)] + slots, y, -1, lambda px, py, pz: spec.uv_front(sku, px, pz))
    m.part = 'cover_plate'
    m.fill('detail', [fx.ccw(lid)] + slots, y + 1.5, 1, spec.swatch_uv('psu-body'))
    m.wall('psu-body', fx.ccw(lid), y, y + 1.5, inward=False)
    for s in slots:
        m.wall('psu-body', s, y, y + 1.5, inward=True)
    for x in (-208, 208):
        m.frustum('screw', 'screw', x, y, 101, 3.4, 3.0, .35, -1, n=12)
    m.wall('jack-plastic', badge, y - .15, y, inward=False)
    m.fill('detail', [badge], y - .15, -1, spec.swatch_uv('jack-plastic'))
    _, _, lx, lz, lh = next(i for i in sku['front'] if i[0] == 'logo')
    lw = lh * spec.SKINS['vertiv']['logo_aspect']
    m.part = 'cover_logo'
    m.face('logo', [(lx, y - .3, lz - lh / 2), (lx + lw, y - .3, lz - lh / 2), (lx + lw, y - .3, lz + lh / 2), (lx, y - .3, lz + lh / 2)],
           lambda px, py, pz: ((px - lx) / lw, (pz - lz) / lh + .5), Vector((0, -1, 0)))
    m.part = None
    m.empty('cover_hinge', 0, y, z0 - .8)
    for p in (front, rear):
        p.build()
    objs = m.finish(fx.make_materials(sku['prefix'], sku['skin']))
    for name, location in anchors:
        anchor = bpy.data.objects.new(name, None)
        anchor.location = Vector(location) * .001
        bpy.context.scene.collection.objects.link(anchor)
        objs.append(anchor)
    fx.export(objs, out)


def build_delta_dps2900b(out):
    """CellD 100 shelf in the exact official 4-load-breaker visual option."""
    sku = spec.SKUS['delta-dps2900b']()
    m = fx.Model(sku['prefix'], sku)
    # The published 323 mm is an overall depth. Reserve 0.74 mm for the most
    # proud front detail so the committed GLB stays inside that envelope.
    f0, r0 = -sku['L'] / 2 + .74, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])

    # Official gallery: black control/protection band above three 1U rectifier
    # bays.  A separate panel lets the LCD and breakers recess physically.
    upper = fx.Panel(m, f0 - .45, -1, spec.swatch_uv('psu-body'),
                     sku['W'] - 7, sku['H'] * .5 - 4, skirt=1.8, chamfer=.6)
    band_z = sku['H'] * .25
    upper.outer = [(x, z + band_z) for x, z in upper.outer]
    _pwr_parts(m, upper, sku['upper_parts'], f0 + .1, [])
    # Panel.build() always samples the vendor face atlas; this removable band
    # is black polymer, so emit it through the shared detail palette instead.
    m.fill('detail', [upper.outer] + upper.holes, upper.y, upper.side, spec.swatch_uv('psu-body'))
    for (x0, z0), (x1, z1) in zip(upper.outer, upper.outer[1:] + upper.outer[:1]):
        dx, dz = x1 - x0, z1 - z0
        m.quad('psu-body', [(x0, upper.y, z0), (x1, upper.y, z1),
                            (x1, upper.inn(upper.skirt), z1), (x0, upper.inn(upper.skirt), z0)],
               Vector((dz, 0, -dx)))

    anchors = []
    _pwr_parts(m, front, sku['fparts'], f0 + .1, anchors)
    _pwr_parts(m, rear, sku['rparts'], r0, anchors)
    slot = fx.pit(rear, fx.rect_poly(0, 33, 420, 14, chamfer=1.0), 5.0)  # cables leave at the top of the rear, through foam
    m.fill('detail', [slot], rear.inn(1.2), rear.side, spec.swatch_uv('rubber'))

    # High-voltage warning plaque at the lower-right end of the rectifier row.
    plaque_x, plaque_z = 198.5, -21.0
    m.box('sticker', (plaque_x, f0 - .42, plaque_z), (37, .55, 38), skip='+y')
    m.face('detail', [(plaque_x, f0 - .72, plaque_z + 12),
                      (plaque_x - 11, f0 - .72, plaque_z - 10),
                      (plaque_x + 11, f0 - .72, plaque_z - 10)],
           spec.swatch_uv('led-amber'), Vector((0, -1, 0)))
    m.face('detail', [(plaque_x, f0 - .74, plaque_z + 5),
                      (plaque_x - 5, f0 - .74, plaque_z - 6),
                      (plaque_x + 5, f0 - .74, plaque_z - 6)],
           spec.swatch_uv('cavity'), Vector((0, -1, 0)))

    # Visible fasteners/side seams from Delta's three-quarter product view.
    for x in (-sku['W'] / 2 + 7, sku['W'] / 2 - 7):
        for z in (-sku['H'] / 2 + 8, sku['H'] / 2 - 8):
            fx.screw(front, x, z, r=1.35)
    return _finish(m, sku, front, rear, out, anchors=anchors)


def _perforated_insert(p, x, z, w, h, cols, rows, hole_r=1.65):
    """Recessed silver perforated fascia backed by a dark plenum.

    Eaton's official gallery shows the 5PX/9PX fronts as removable silver
    perforated battery/air panels, not a flat black printed rectangle.  A
    sparse physical grid keeps that depth legible in rack-view renders while
    staying far lighter than modelling every production perforation.
    """
    outer = fx.rect_poly(x, z, w, h, chamfer=1.8)
    p.hole(outer)
    top, back = p.inn(.18), p.inn(2.7)
    usable_w, usable_h = w - 9.0, h - 9.0
    holes = []
    for row in range(rows):
        zz = z + (row - (rows - 1) / 2) * usable_h / max(1, rows - 1)
        stagger = (usable_w / max(1, cols - 1)) * .5 if row % 2 else 0
        for col in range(cols):
            xx = x + (col - (cols - 1) / 2) * usable_w / max(1, cols - 1) + stagger
            if abs(xx - x) < w / 2 - 4.0:
                holes.append(fx.circle_poly(xx, zz, hole_r, 8))
    p.m.fill('detail', [outer] + holes, top, p.side, 'nickel')
    p.m.wall('nickel-dark', outer, p.y, back, inward=False)
    for hole in holes:
        p.m.wall('nickel-dark', hole, top, back, inward=True)
    p.m.fill('detail', [outer], back, p.side, 'cavity')


def _control_fascia(p, x, z, w, h, screen_w, screen_h):
    """9PX/5PX removable LCD bezel with a blue screen and five hard keys."""
    outer = fx.rect_poly(x, z, w, h, chamfer=2.0)
    screen_z = z + 7.0
    screen = fx.rect_poly(x, screen_z, screen_w, screen_h, chamfer=1.0)
    p.hole(outer)
    top, back = p.inn(.12), p.inn(2.1)
    p.m.fill('detail', [outer, screen], top, p.side, 'jack-plastic')
    p.m.wall('cavity-wall', outer, p.y, back, inward=False)
    p.m.wall('cavity-wall', screen, top, back, inward=True)
    p.m.fill('detail', [screen], back, p.side, 'card-slot')
    p.m.controls.append(('scr', p, x, screen_z, screen_w - 2.4, screen_h - 2.4, None))
    # Screen content is an authored status cue, not copied vendor artwork.
    display_y = p.inn(1.72)
    p.m.box('led-blue', (x, display_y, screen_z), (screen_w - 2.4, .22, screen_h - 2.4), skip=p.back)
    for dz, width in ((6.0, .54), (1.5, .72), (-3.0, .43)):
        p.m.box('usb-white', (x - screen_w * .07, p.inn(1.54), screen_z + dz),
                (screen_w * width, .14, 1.3), skip=p.back)
    # Pale bezel rim around the dark LCD window so the control module reads on the dark fascia (RC21 R19-02).
    for dz in (-1, 1):
        p.m.box('nickel', (x, p.inn(.06), z + dz * (h / 2 - 1.2)), (w - 4.0, .08, 1.6), skip=p.back)
    # Four status LEDs (on-line / on-battery / alarm / bypass) right of the screen; the LED mapping is an authored cue.
    for i, (name, sw) in enumerate((('sys', 'led-green'), ('batt', 'led-amber'), ('alm', 'led-red'), ('bypass', 'led-amber'))):
        p.m.led_quad(f'led_sys_{name}', fx.Plane(p.m, p.inn(.05), p.side), x + screen_w / 2 + 6.0, screen_z + 9.0 - i * 6.0, 3.0, 3.0, 'led-off', palette=sw)
    key_y = p.inn(.08)
    pitch = min(13.0, (w - 24.0) / 4)
    for i in range(5):
        p.m.box('button', (x + (i - 2) * pitch, key_y, z - h * .32), (8.2, .10, 6.0), skip=p.back)
        # which key does what is UNVERIFIED (the user's guide could not be opened): an authored order
        p.m.controls.append(('btn', p, x + (i - 2) * pitch, z - h * .32, 8.2, 6.0, ('esc', 'down', 'up', 'ok', 'power')[i]))
    # Real bezels release from two finger pockets beside the centre module.
    for side in (-1, 1):
        p.m.frustum('rubber', 'rubber', x + side * (w / 2 - 5.0), p.inn(.4), z,
                    3.4, 2.8, .35, p.side, n=12)


def _eaton_front_5px(front, sku):
    _perforated_insert(front, -45.0, 0, 330.0, sku['H'] - 12.0, 48, 8, 1.55)
    # The 5PX badge is carried on a small pale plaque over the grille.
    front.m.box('sticker', (-174.0, front.inn(.16), 10.0), (38.0, .06, 18.0), skip=front.back)
    _control_fascia(front, 171.0, 0, 86.0, sku['H'] - 12.0, 50.0, 29.0)


def _eaton_front_9px(front, sku):
    _perforated_insert(front, -143.0, 0, 142.0, sku['H'] - 12.0, 19, 8, 1.65)
    _control_fascia(front, 0, 0, 110.0, sku['H'] - 12.0, 55.0, 31.0)
    _perforated_insert(front, 143.0, 0, 142.0, sku['H'] - 12.0, 19, 8, 1.65)


def _build_eaton_rack_ups(key, out, family):
    """Family-faithful 2U Eaton UPS using the exact SKU envelope/inventory."""
    sku = spec.SKUS[key]()
    m = fx.Model(sku['prefix'], sku)
    f0, r0 = -sku['L'] / 2, sku['L'] / 2
    front, rear = _chassis(m, sku, f0, r0)
    _ears(m, sku, f0, spec.SKINS[sku['skin']]['ear'])
    if family == '5px':
        _eaton_front_5px(front, sku)
        fx.fan_tray(rear, 145, 0, 62, 58, 24)
    else:
        _eaton_front_9px(front, sku)
        fx.fan_tray(rear, 145, 0, 62, 58, 24)
    anchors = []
    _pwr_parts(m, rear, sku['rparts'], r0, anchors)
    # Rear sheet-metal fasteners are visible in every official product view.
    for x in (-sku['W'] / 2 + 8, sku['W'] / 2 - 8):
        for z in (-sku['H'] / 2 + 8, sku['H'] / 2 - 8):
            fx.screw(rear, x, z, r=1.35)
    if sku.get('ebm'):
        ru_ups, ru_ebm, count = sku['ebm']
        anchors += [(f'slot_ebm{k}', (0, f0 + .1, -44.45 * (ru_ups / 2 + ru_ebm * (k - .5))))
                    for k in range(1, count + 1)]
    _emit_hooks(m, sku, front, rear)
    return _finish(m, sku, front, rear, out, anchors=anchors)


def build_eaton_5px1500(out):
    return _build_eaton_rack_ups('eaton-5px1500', out, '5px')


def build_eaton_9px3000irt2u(out):
    return _build_eaton_rack_ups('eaton-9px3000irt2u', out, '9px')


def build_eaton_9px3000rt(out):
    return _build_eaton_rack_ups('eaton-9px3000rt', out, '9px')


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
    'k79': (fk79.build_k79, os.path.join('brands', 'mikrotik', 'k79-rackmount.glb')),
    'hex': (_rollout('hex'), os.path.join('brands', 'mikrotik', 'hex-rb750gr3.glb')),
    'cap-ax': (_rollout('cap-ax'), os.path.join('brands', 'mikrotik', 'cap-ax.glb')),
    'ltap': (_rollout('ltap'), os.path.join('brands', 'mikrotik', 'ltap-lte7-kit.glb')),
    'icx7850': (build_icx7850, os.path.join('brands', 'ruckus', 'icx7850-32q.glb')),
    'huawei-bbu5900': (_rollout('huawei-bbu5900'), os.path.join('brands', 'huawei', 'bbu5900.glb')),
    'huawei-ma5800-x7': (lambda out: build_stacked_olt('huawei-ma5800-x7', out), os.path.join('brands', 'huawei', 'ma5800-x7.glb')),
    'huawei-ma5800-x2': (lambda out: build_stacked_olt('huawei-ma5800-x2', out), os.path.join('brands', 'huawei', 'ma5800-x2.glb')),
    'huawei-ne40e': (_rollout('huawei-ne40e'), os.path.join('brands', 'huawei', 'ne40e-m2k.glb')),
    'huawei-s5735': (_rollout('huawei-s5735'), os.path.join('brands', 'huawei', 's5735-l48t4s-a-v2.glb')),
    'huawei-eg8145': (_rollout('huawei-eg8145'), os.path.join('brands', 'huawei', 'eg8145x6-10.glb')),
    'nokia-lightspan-fx16': (_rollout('nokia-lightspan-fx16'), os.path.join('brands', 'nokia', 'lightspan-fx16.glb')),
    'nokia-1830-pss32': (_rollout('nokia-1830-pss32'), os.path.join('brands', 'nokia', '1830-pss32.glb')),
    'dzs-velocity-v14': (_rollout('dzs-velocity-v14'), os.path.join('brands', 'dzs', 'velocity-v14.glb')),
    'iskratel-lumia-t14': (_rollout('iskratel-lumia-t14'), os.path.join('brands', 'iskratel', 'lumia-t14.glb')),
    'raisecom-iscom6860': (_rollout('raisecom-iscom6860'), os.path.join('brands', 'raisecom', 'iscom6860-10.glb')),
    'raisecom-iscom6800e-7': (_rollout('raisecom-iscom6800e-7'), os.path.join('brands', 'raisecom', 'iscom6800e-7.glb')),
    'zte-c620': (_rollout('zte-c620'), os.path.join('brands', 'zte', 'zxa10-c620.glb')),
    'zte-f6600p': (_rollout('zte-f6600p'), os.path.join('brands', 'zte', 'f6600p.glb')),
    'arista-7050sx3': (_rollout('arista-7050sx3'), os.path.join('brands', 'arista', '7050sx3-48yc8c.glb')),
    'arista-7050cx3': (_rollout('arista-7050cx3'), os.path.join('brands', 'arista', '7050cx3-32c.glb')),
    'fortinet-fg120g': (_rollout('fortinet-fg120g'), os.path.join('brands', 'fortinet', 'fg-120g.glb')),
    'paloalto-pa3410': (_rollout('paloalto-pa3410'), os.path.join('brands', 'paloalto', 'pa-3410.glb')),
    'paloalto-pa5550': (_rollout('paloalto-pa5550'), os.path.join('brands', 'paloalto', 'pa-5550.glb')),
    'ubiquiti-udm-pro': (_rollout('ubiquiti-udm-pro'), os.path.join('brands', 'ubiquiti', 'udm-pro.glb')),
    'ubiquiti-usw-pro-48': (_rollout('ubiquiti-usw-pro-48'), os.path.join('brands', 'ubiquiti', 'usw-pro-48.glb')),
    'ubiquiti-u6-pro': (_rollout('ubiquiti-u6-pro'), os.path.join('brands', 'ubiquiti', 'u6-pro.glb')),
    'ubiquiti-u7-pro': (_rollout('ubiquiti-u7-pro'), os.path.join('brands', 'ubiquiti', 'u7-pro.glb')),
    'aruba-2930f': (_rollout('aruba-2930f'), os.path.join('brands', 'hpe-aruba', '2930f-48g-poe-4sfpp.glb')),
    'dell-r760': (_server('dell-r760'), os.path.join('brands', 'dell', 'poweredge-r760.glb')),
    'lenovo-sr650-v4': (_server('lenovo-sr650-v4'), os.path.join('brands', 'lenovo', 'sr650-v4.glb')),
    'supermicro-sys112': (_server('supermicro-sys112'), os.path.join('brands', 'supermicro', 'sys-112c-tn.glb')),
    'gigabyte-r264': (_server('gigabyte-r264'), os.path.join('brands', 'gigabyte', 'r264-s30-aav1.glb')),
    'inspur-nf5280g7': (_server('inspur-nf5280g7'), os.path.join('brands', 'inspur', 'nf5280g7.glb')),
    'qct-d55q-2u': (_server('qct-d55q-2u'), os.path.join('brands', 'qct', 'd55q-2u.glb')),
    'wiwynn-sv328r': (_server('wiwynn-sv328r'), os.path.join('brands', 'wiwynn', 'sv328r.glb')),
    'netapp-aff-a90': (_server('netapp-aff-a90'), os.path.join('brands', 'netapp', 'aff-a90.glb')),
    'ibm-fs5600': (_server('ibm-fs5600'), os.path.join('brands', 'ibm', 'flashsystem-5600.glb')),
    'pure-x70-r5': (_server('pure-x70-r5'), os.path.join('brands', 'pure', 'flasharray-x70-r5.glb')),
    'hitachi-vsp-one': (_server('hitachi-vsp-one'), os.path.join('brands', 'hitachi', 'vsp-one-block.glb')),
    'tplink-er8411': (_rollout('tplink-er8411'), os.path.join('brands', 'tp-link', 'omada-er8411.glb')),
    'tplink-sg3428x': (_rollout('tplink-sg3428x'), os.path.join('brands', 'tp-link', 'omada-sg3428x.glb')),
    'netgear-m4300': (_rollout('netgear-m4300'), os.path.join('brands', 'netgear', 'm4300-52g-poe-plus.glb')),
    'dlink-dgs3630': (_rollout('dlink-dgs3630'), os.path.join('brands', 'd-link', 'dgs-3630-52pc.glb')),
    'zyxel-xgs4600': (_rollout('zyxel-xgs4600'), os.path.join('brands', 'zyxel', 'xgs4600-52f.glb')),
    'ruckus-icx8200': (_rollout('ruckus-icx8200'), os.path.join('brands', 'ruckus', 'icx8200-48p.glb')),
    'ruckus-r770': (_rollout('ruckus-r770'), os.path.join('brands', 'ruckus', 'r770.glb')),
    'h3c-s6530x': (_rollout('h3c-s6530x'), os.path.join('brands', 'h3c', 's6530x-48y8c.glb')),
    'allied-x230': (_rollout('allied-x230'), os.path.join('brands', 'allied-telesis', 'x230-28gp.glb')),
    'fs-s5860': (_rollout('fs-s5860'), os.path.join('brands', 'fs-com', 's5860-48sc.glb')),
    'moxa-mds-g4028': (_rollout('moxa-mds-g4028'), os.path.join('brands', 'moxa', 'mds-g4028-l3-4xgs.glb')),
    'moxa-edr-g9010': (_rollout('moxa-edr-g9010'), os.path.join('brands', 'moxa', 'edr-g9010-vpn-2mgsfp.glb')),
    'checkpoint-1800': (_rollout('checkpoint-1800'), os.path.join('brands', 'checkpoint', 'quantum-spark-1800.glb')),
    'sophos-xgs3300': (_rollout('sophos-xgs3300'), os.path.join('brands', 'sophos', 'xgs-3300.glb')),
    'sonicwall-nsa2800': (_rollout('sonicwall-nsa2800'), os.path.join('brands', 'sonicwall', 'nsa-2800.glb')),
    'watchguard-m395': (_rollout('watchguard-m395'), os.path.join('brands', 'watchguard', 'firebox-m395.glb')),
    'watchguard-m695': (_rollout('watchguard-m695'), os.path.join('brands', 'watchguard', 'firebox-m695.glb')),
    'barracuda-f400c': (_rollout('barracuda-f400c'), os.path.join('brands', 'barracuda', 'cloudgen-f400c.glb')),
    'hillstone-a2600': (_rollout('hillstone-a2600'), os.path.join('brands', 'hillstone', 'sg-6000-a2600-in.glb')),
    'stormshield-sn2200': (_rollout('stormshield-sn2200'), os.path.join('brands', 'stormshield', 'sn2200.glb')),
    'netgate-8200': (_rollout('netgate-8200'), os.path.join('brands', 'netgate', '8200-max.glb')),
    'edgecore-as7726': (_rollout('edgecore-as7726'), os.path.join('brands', 'edgecore', 'as7726-32x.glb')),
    'netberg-aurora615': (_rollout('netberg-aurora615'), os.path.join('brands', 'netberg', 'aurora-615.glb')),
    'netberg-aurora830': (_rollout('netberg-aurora830'), os.path.join('brands', 'netberg', 'aurora-830.glb')),
    'ufispace-s9600': (_rollout('ufispace-s9600'), os.path.join('brands', 'ufispace', 's9600-72xc.glb')),
    'nvidia-sn5600': (_rollout('nvidia-sn5600'), os.path.join('brands', 'nvidia', 'sn5600.glb')),
    'ciena-6500': (_rollout('ciena-6500'), os.path.join('brands', 'ciena', '6500-d14-s14.glb')),
    'smartoptics-dcpm': (_rollout('smartoptics-dcpm'), os.path.join('brands', 'smartoptics', 'dcp-m-mux.glb')),
    'padtec-combiner': (_rollout('padtec-combiner'), os.path.join('brands', 'padtec', 'combiner-10g-odu-xc.glb')),
    'ekinops-c200hc': (_rollout('ekinops-c200hc'), os.path.join('brands', 'ekinops', 'ekinops360-c200hc.glb')),
    'fujitsu-t310': (_rollout('fujitsu-t310'), os.path.join('brands', 'fujitsu', '1finity-t310.glb')),
    'adtran-fsp3000': (_rollout('adtran-fsp3000'), os.path.join('brands', 'adtran', 'fsp3000-cloudconnect-sh1r.glb')),
    'adtran-sdx6320': (_rollout('adtran-sdx6320'), os.path.join('brands', 'adtran', 'sdx-6320.glb')),
    'ceragon-ip50gp': (_rollout('ceragon-ip50gp'), os.path.join('brands', 'ceragon', 'ip-50gp.glb')),
    'radwin-jet-duo': (_rollout('radwin-jet-duo'), os.path.join('brands', 'radwin', 'jet-duo-5ghz.glb')),
    'tarana-g2': (_rollout('tarana-g2'), os.path.join('brands', 'tarana', 'g2-base-node.glb')),
    'mimosa-b6x': (_rollout('mimosa-b6x'), os.path.join('brands', 'mimosa', 'b6x-backhaul.glb')),
    'cambium-xv3': (_rollout('cambium-xv3'), os.path.join('brands', 'cambium', 'xv3-8.glb')),
    'fiberhome-an5506': (_rollout('fiberhome-an5506'), os.path.join('brands', 'fiberhome', 'an5506-01-a.glb')),
    'skyworth-gn630v': (_rollout('skyworth-gn630v'), os.path.join('brands', 'skyworth', 'gn630v.glb')),
    'glcom-x822u': (_rollout('glcom-x822u'), os.path.join('brands', 'glcom', 'gl-x822u-mtk.glb')),
    'comtrend-grg4361': (_rollout('comtrend-grg4361'), os.path.join('brands', 'comtrend', 'grg-4361.glb')),
    'hitron-nova2208': (_rollout('hitron-nova2208'), os.path.join('brands', 'hitron', 'nova2208.glb')),
    'actiontec-xg99m': (_rollout('actiontec-xg99m'), os.path.join('brands', 'actiontec', 'xg-99m.glb')),
    'vantiva-fxa530z': (_rollout('vantiva-fxa530z'), os.path.join('brands', 'vantiva', 'fxa530z.glb')),
    'humax-bgw320': (_rollout('humax-bgw320'), os.path.join('brands', 'humax', 'bgw320-500.glb')),
    'ericsson-baseband-6648': (_rollout('ericsson-baseband-6648'), os.path.join('brands', 'ericsson', 'baseband-6648.glb')),
    'solid-nbiu': (_rollout('solid-nbiu'), os.path.join('brands', 'solid', 'alliance-nbiu.glb')),
    'benetel-ran650': (_rollout('benetel-ran650'), os.path.join('brands', 'benetel', 'ran650.glb')),
    'airspan-airstrand2200': (_rollout('airspan-airstrand2200'), os.path.join('brands', 'airspan', 'airstrand-2200.glb')),
    'samsung-mt6402': (_rollout('samsung-mt6402'), os.path.join('brands', 'samsung', 'mmu-mt6402-48a.glb')),
    'mavenir-mr44ea': (_rollout('mavenir-mr44ea'), os.path.join('brands', 'mavenir', 'b12-4t4r-mr44ea.glb')),
    'comba-cws4240': (_rollout('comba-cws4240'), os.path.join('brands', 'comba', 'cws-4240-71.glb')),
    'grandstream-gwn7660': (_rollout('grandstream-gwn7660'), os.path.join('brands', 'grandstream', 'gwn7660.glb')),
    'engenius-ecw230': (_rollout('engenius-ecw230'), os.path.join('brands', 'engenius', 'ecw230.glb')),
    'araknis-an520': (_rollout('araknis-an520'), os.path.join('brands', 'araknis', 'an-520-ap-i.glb')),
    'hikvision-3wap622': (_rollout('hikvision-3wap622'), os.path.join('brands', 'hikvision', 'ds-3wap622e-si.glb')),
    'peplink-ap-one-ax': (_rollout('peplink-ap-one-ax'), os.path.join('brands', 'peplink', 'ap-one-ax.glb')),
    'tenda-i27': (_rollout('tenda-i27'), os.path.join('brands', 'tenda', 'i27.glb')),
    'fortinet-fg700g': (_rollout('fortinet-fg700g'), os.path.join('brands', 'fortinet', 'fg-700g.glb')),
    'fortinet-fg200g': (_rollout('fortinet-fg200g'), os.path.join('brands', 'fortinet', 'fg-200g.glb')),
    'sonicwall-nssp15700': (_rollout('sonicwall-nssp15700'), os.path.join('brands', 'sonicwall', 'nssp-15700.glb')),
    'celestica-ds5000': (_rollout('celestica-ds5000'), os.path.join('brands', 'celestica', 'ds5000.glb')),
    'celestica-es1500': (_rollout('celestica-es1500'), os.path.join('brands', 'celestica', 'es1500-48.glb')),
    'ericsson-6678': (_rollout('ericsson-6678'), os.path.join('brands', 'ericsson', 'router-6678.glb')),
    'juniper-mx301': (_rollout('juniper-mx301'), os.path.join('brands', 'juniper', 'mx301.glb')),
    'mikrotik-e50ug': (_rollout('mikrotik-e50ug'), os.path.join('brands', 'mikrotik', 'e50ug.glb')),
    'paloalto-pa560': (_rollout('paloalto-pa560'), os.path.join('brands', 'paloalto', 'pa-560.glb')),
    'fortinet-fg900g': (_rollout('fortinet-fg900g'), os.path.join('brands', 'fortinet', 'fg-900g.glb')),
    'draytek-vigor3912': (_rollout('draytek-vigor3912'), os.path.join('brands', 'draytek', 'vigor3912.glb')),
    'draytek-q2200x': (_rollout('draytek-q2200x'), os.path.join('brands', 'draytek', 'vigorswitch-q2200x.glb')),
    'sangfor-nsf7500': (_rollout('sangfor-nsf7500'), os.path.join('brands', 'sangfor', 'athena-nsf-7500a-i.glb')),
    'ericsson-6671': (_rollout('ericsson-6671'), os.path.join('brands', 'ericsson', 'router-6671.glb')),
    'ruijie-nbr6215': (_rollout('ruijie-nbr6215'), os.path.join('brands', 'ruijie', 'rg-nbr6215-e.glb')),
    'forcepoint-n60l': (_rollout('forcepoint-n60l'), os.path.join('brands', 'forcepoint', 'n60l.glb')),
    'baicells-neutrino430': (_rollout('baicells-neutrino430'), os.path.join('brands', 'baicells', 'neutrino430.glb')),
    'cisco-n93180yc-fx3': (_rollout('cisco-n93180yc-fx3'), os.path.join('brands', 'cisco', 'n93180yc-fx3.glb')),
    'nokia-ixr-d3l': (_rollout('nokia-ixr-d3l'), os.path.join('brands', 'nokia', '7220-ixr-d3l.glb')),
    'nokia-sr1se': (_rollout('nokia-sr1se'), os.path.join('brands', 'nokia', '7750-sr-1se.glb')),
    'hpe-dl380-gen12': (_server('hpe-dl380-gen12'), os.path.join('brands', 'hpe', 'dl380-gen12-8sff.glb')),
    'vertiv-gxt5': (_power('vertiv-gxt5'), os.path.join('brands', 'vertiv', 'liebert-gxt5-3000irt2uxl.glb')),
    'apc-smt3000': (_power('apc-smt3000'), os.path.join('brands', 'apc', 'smt3000rmi2uc.glb')),
    'apc-srt5k': (_power('apc-srt5k'), os.path.join('brands', 'apc', 'srt5krmxli.glb')),
    'apc-srtl3k': (_power('apc-srtl3k'), os.path.join('brands', 'apc', 'srtl3krm1uic.glb')),
    'cyberpower-ol3000e': (_power('cyberpower-ol3000e'), os.path.join('brands', 'cyberpower', 'ol3000ertxl2u.glb')),
    'cyberpower-ol3000': (_power('cyberpower-ol3000'), os.path.join('brands', 'cyberpower', 'ol3000rtxl2u.glb')),
    'raritan-px4': (_power('raritan-px4'), os.path.join('brands', 'raritan', 'px4-5161-e7m27.glb')),
    'apc-apdu9941': (_power('apc-apdu9941'), os.path.join('brands', 'apc', 'apdu9941.glb')),
    'cyberpower-pdu44005': (_power('cyberpower-pdu44005'), os.path.join('brands', 'cyberpower', 'pdu44005.glb')),
    'vertiv-netsure7100': (build_vertiv_netsure7100, os.path.join('brands', 'vertiv', 'netsure-7100-17k5.glb')),
    'vertiv-pss4850': (_power('vertiv-pss4850'), os.path.join('brands', 'vertiv', 'pss4850-23gv.glb')),
    'vertiv-invcassette': (_power('vertiv-invcassette'), os.path.join('brands', 'vertiv', 'netsure-inverter-cassette.glb')),
    'delta-dph80k': (lambda out: build_cabinet('delta-dph80k', out), os.path.join('brands', 'delta', 'modulon-dph-80k.glb')),
    'huawei-ups5000e': (lambda out: build_cabinet('huawei-ups5000e', out), os.path.join('brands', 'huawei', 'ups5000-e-120k-fm.glb')),
    'ale-os6560': (_rollout('ale-os6560'), os.path.join('brands', 'ale', 'os6560-p48x4.glb')),
    'juniper-ex4400': (_rollout('juniper-ex4400'), os.path.join('brands', 'juniper', 'ex4400-48p.glb')),
    'zte-5960-4m': (_rollout('zte-5960-4m'), os.path.join('brands', 'zte', 'zxr10-5960-4m-hc.glb')),
    'zte-5960-56qu': (_rollout('zte-5960-56qu'), os.path.join('brands', 'zte', 'zxr10-5960-56qu-hc.glb')),
    'zte-9904s': (_rollout('zte-9904s'), os.path.join('brands', 'zte', 'zxr10-9904-s.glb')),
    'zte-9908': (_rollout('zte-9908'), os.path.join('brands', 'zte', 'zxr10-9908.glb')),
    'bdcom-gp3600': (_rollout('bdcom-gp3600'), os.path.join('brands', 'bdcom', 'gp3600-8cgp.glb')),
    'cdata-fd1700s': (_rollout('cdata-fd1700s'), os.path.join('brands', 'c-data', 'fd1700s.glb')),
    'vsol-v5600x7': (_rollout('vsol-v5600x7'), os.path.join('brands', 'vsol', 'v5600x7.glb')),
    'extreme-slx9740': (_rollout('extreme-slx9740'), os.path.join('brands', 'extreme', 'slx-9740-40c.glb')),
    'cyberpower-pdu81105': (_power('cyberpower-pdu81105'), os.path.join('brands', 'cyberpower', 'pdu81105.glb')),
    'delta-dps2900b': (build_delta_dps2900b, os.path.join('brands', 'delta', 'dps-2900b-48-3.glb')),
    'eaton-5px1500': (build_eaton_5px1500, os.path.join('brands', 'eaton', '5px1500rtng2.glb')),
    'eaton-9px3000irt2u': (build_eaton_9px3000irt2u, os.path.join('brands', 'eaton', '9px3000irt2u.glb')),
    'eaton-9px3000rt': (build_eaton_9px3000rt, os.path.join('brands', 'eaton', '9px3000rt.glb')),
    'vertiv-geist-vp8886': (_power('vertiv-geist-vp8886'), os.path.join('brands', 'vertiv', 'geist-vp8886.glb')),
}
BUILDERS.update(rack_models.BUILDERS)  # enclosures (RACK-1): rack-apc, rack-rittal -> public/3d/racks/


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


def _module_label(text, width, height, material, y_mm=-.099, z_mm=None):
    """Small built-in-font face label; no vendor artwork or external font asset."""
    bpy.ops.object.text_add(location=(0, y_mm * .001, (height / 2 - 4.2 if z_mm is None else z_mm) * .001),
                            rotation=(math.pi / 2, 0, 0))
    obj = bpy.context.object
    obj.name = 'module-label'
    obj.data.body = text
    obj.data.align_x = 'CENTER'
    obj.data.align_y = 'CENTER'
    scale = min(.0032, width * .001 / max(8, len(text) * .64))
    obj.scale = (scale, scale, scale)
    bpy.ops.object.convert(target='MESH')
    obj.data.materials.append(material)
    return obj


def _rear_labels(entries, material_name, color=(.78, .80, .78, 1), y_mm=.18):
    """Join small +Y-facing service labels into one low-cost draw object."""
    ink = bpy.data.materials.new(material_name)
    ink.diffuse_color = color
    labels = []
    for text, x, z, scale in entries:
        bpy.ops.object.text_add(location=(x * .001, y_mm * .001, z * .001),
                                rotation=(math.pi / 2, 0, math.pi))
        obj = bpy.context.object
        obj.name = f'{material_name}-{text.lower().replace(" ", "-")}'
        obj.data.body = text
        obj.data.align_x = 'CENTER'
        obj.data.align_y = 'CENTER'
        obj.scale = (scale, scale, scale)
        bpy.ops.object.convert(target='MESH')
        obj.data.materials.append(ink)
        labels.append(obj)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in labels:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = labels[0]
    bpy.ops.object.join()
    labels[0].name = material_name
    return labels[0]


def _board_module(out, label, width, height, depth, ports, skin='cisco', columns=None):
    """Front-inserted board/NIM FRU. Origin is the host slot's exterior face."""
    sku = spec.c9300()
    prefix = label.lower().replace('+', 'p').replace(' ', '-')
    m = fx.Model(prefix, sku)
    # RC4 round 3: a board's faceplate sits 2.75 mm into the slot so its ejector levers can stand proud of it while the
    # module still ends at the slot face (y = -0.1, the published envelope); a filler panel stays flush.
    filler = not ports and not label
    rec = 0.0 if filler else 2.75
    panel = fx.Panel(m, -.1 + rec, -1, spec.swatch_uv('psu-body'), width, height, skirt=2, chamfer=.7)
    m.box('psu-body', (0, (depth + rec) / 2, 0), (width, depth - rec, height), skip='-y')

    total = sum(count for _, count in ports)
    max_w = max((17.2 if kind == 'qsfp' else 13.4 if kind in ('sfp', 'sfp+') else 11.9
                 for kind, _ in ports), default=11.9)
    room = width - (10 if columns else 18)
    columns = columns or max(1, min(total, max(1, int(room // (max_w + 2)))))
    rows = max(1, math.ceil(total / columns))
    pitch_x = min(max_w + 2.2, room / max(1, columns))
    pitch_z = min(13.5, (height - 18) / max(1, rows))
    points = []
    for i in range(total):
        col, row = i % columns, i // columns
        points.append(((col - (columns - 1) / 2) * pitch_x, (rows - 1) * pitch_z / 2 - row * pitch_z - 2))
    cursor = 0
    for i, (x, z) in enumerate(points):  # where the viewer plugs a cable into the module's own ports
        kind = [k for k, count in ports for _ in range(count)][i]
        m.empty(f'port_{i + 1:03d}', x, -.1 + rec, z, plane='front', type={'sfp+': 'sfp'}.get(kind, kind), ordinal=i + 1)
    for kind, count in ports:
        for x, z in points[cursor:cursor + count]:
            if kind in ('sfp', 'sfp+'):
                fx.sfp_cage(panel, x, z)
            elif kind == 'qsfp':
                fx.qsfp_cage(panel, x, z)
            elif kind == 'rj45':
                fx.rj45(panel, x, z, leds=('led-off', 'led-off'))
            else:
                fx.socket(panel, x, z, 14, 8)
        cursor += count
    for x in (-width / 2 + 4.5, width / 2 - 4.5):
        fx.screw(panel, x, -height / 2 + 4.5, r=1.35)
        if filler:  # filler panel: captive screw at both ends, no LEDs
            fx.screw(panel, x, height / 2 - 4.5, r=1.35)
    if not filler:
        for x, sw in ((-width / 2 + 5, 'led-green'), (-width / 2 + 10, 'led-off')):
            fx.led(panel, x, height / 2 - 4.5, sw, r=.7)
    # Real ejector levers from the recessed faceplate out to the slot face (pivot block, lever, dark finger notch);
    # they used to be 0.1 mm flush cues.
    lever_y, lever_d = (rec - .1) / 2 - .05, rec
    if filler:
        pass
    elif height > 100:
        for z, sz in ((-height / 2 + 14, 1), (height / 2 - 14, -1)):
            m.box('nickel-dark', (width / 2 - 4, rec - 1.0, z + sz * 8), (6, 2.0, 5), skip='+y')
            m.box('psu-handle', (width / 2 - 4, lever_y, z), (5, lever_d, 20), skip='+y')
            m.box('cavity', (width / 2 - 4, -.11, z - sz * 6), (3, .02, 4), skip='+y')
    else:
        m.box('psu-handle', (width / 2 - 5, lever_y, 0), (6, lever_d, height - 12), skip='+y')
        m.box('cavity', (width / 2 - 5, -.11, height / 2 - 10), (3.5, .02, 4), skip='+y')
    panel.build()
    # Reuse the vendor atlas; module labels are geometry, so no per-part texture is needed.
    materials = fx.make_materials('c9300', skin)
    objs = m.finish(materials)
    label_mat = bpy.data.materials.new(f'{prefix}-label')
    label_mat.diffuse_color = (.82, .84, .86, 1)
    objs.append(_module_label(label, width, height, label_mat))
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
    'jpsu-850w-ac-afo': ('psu', 70, 34, 200, True),
    'jpsu-850w-dc-afo': ('psu', 70, 34, 200, False),
    'jpsu-850w-hv-afo': ('psu', 70, 34, 200, False),
    'jnp-fan3-1ru': ('fan', 35, 34, 14, False),
    'sp-fg400f-ps': ('psu', 68, 34, 180, True),
    'sp-fg400f-dc-ps': ('psu', 68, 34, 180, False),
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
    'aps550w': ('psu', 68, 34, 170, True),
    'aps1000w': ('psu', 68, 34, 170, True),
    'rps19-e': ('psu', 60, 36, 200, True),
    'rps19-i': ('psu', 60, 36, 200, True),
    'rps19dc-e': ('psu', 60, 36, 200, False),
    'rps19dc-i': ('psu', 60, 36, 200, False),
    'icx-fan12-e': ('fan', 34, 36, 15),
    'icx-fan12-i': ('fan', 34, 36, 15),
    'psm-c550wac': ('psu', 68, 34, 200, True),
    'fs-s5860-48sc-fan': ('fan', 40, 34, 14.5),
    'psr250-12a': ('psu', 68, 34, 180, True),
    'psr250-12a1': ('psu', 68, 34, 180, True),
    'psr450-12d': ('psu', 68, 34, 180, False),
    'lspm1fansa-sn': ('fan', 38, 34, 14),
    'lspm1fansb-sn': ('fan', 38, 34, 14),
    'pwr-hv-p48-a': ('psu', 66, 50, 110, True),
    'pwr-lv-p48-a': ('psu', 66, 50, 110, False),
    'pwr-hv-np': ('psu', 66, 50, 110, True),
    'pwr-lv-np': ('psu', 66, 50, 110, False),
    'h901pila': ('psu', 68, 60, 180, False),
    'h902pila': ('psu', 68, 60, 180, False),
    'cr5b2pwrac01': ('psu', 68, 60, 180, True),
    'cr5b2pwrdc01': ('psu', 68, 60, 180, False),
    'pan-pa3400-psu-ac-450w': ('psu', 68, 34, 180, True),
    'pan-pa3400-psu-dc-450w': ('psu', 68, 34, 180, False),
    'pan-pa-5500-pwr-2700-ac': ('psu', 66, 56, 220, True),
    'pan-pa-5500-pwr-2000-dc': ('psu', 66, 56, 220, False),
    'pan-pa-fan-2ru-a': ('fan', 40, 56, 17, False),
    'a9k-24x10ge-1g-se': ('board', {'label': 'A9K-24X10GE-1G-SE', 'width': 380, 'height': 34, 'depth': 90, 'ports': [('sfp', 24)]}),
    'a9k-4x100ge-qsfp28': ('board', {'label': 'A9K-4X100GE-QSFP28', 'width': 380, 'height': 34, 'depth': 90, 'ports': [('qsfp', 4)]}),
    'a9k-rsp5-se': ('board', {'label': 'A9K-RSP5-SE', 'width': 380, 'height': 34, 'depth': 90, 'ports': [('rj45', 2)]}),
    'c-nim-wan-2x': ('board', {'label': 'C-NIM-WAN-2X', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('sfp', 2)]}),
    'c-nim-wan-4s': ('board', {'label': 'C-NIM-WAN-4S', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('sfp', 4)]}),
    'c-nim-1m': ('board', {'label': 'C-NIM-1M', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('rj45', 1)]}),
    'c-nim-8t': ('board', {'label': 'C-NIM-8T', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('rj45', 8)]}),
    'nim-2t': ('board', {'label': 'NIM-2T', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('serial', 2)]}),
    'nim-4t': ('board', {'label': 'NIM-4T', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('serial', 4)]}),
    'c-nim-1x': ('board', {'label': 'C-NIM-1X', 'width': 100, 'height': 34, 'depth': 100, 'ports': [('sfp', 1)]}),
    'c9300-nm-4g': ('board', {'label': 'C9300-NM-4G', 'width': 69, 'height': 36, 'depth': 40, 'ports': [('sfp', 4)]}),
    'c9300-nm-8x': ('board', {'label': 'C9300-NM-8X', 'width': 69, 'height': 36, 'depth': 40, 'ports': [('sfp', 8)], 'columns': 4}),
    'c9300-nm-2q': ('board', {'label': 'C9300-NM-2Q', 'width': 69, 'height': 36, 'depth': 40, 'ports': [('qsfp', 2)]}),
    'c9300-nm-2y': ('board', {'label': 'C9300-NM-2Y', 'width': 69, 'height': 36, 'depth': 40, 'ports': [('sfp', 2)]}),
    'c9300-nm-blank': ('board', {'label': 'C9300-NM-BLANK', 'width': 69, 'height': 36, 'depth': 5, 'ports': []}),
}


_OLT_MODULE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                               'network', 'devices', 'packs', 'modules', 'modules')
_OLT_BOARD_FILES = {
    'huawei-ma5800-boards.json': ('huawei', 342, 22, 120),
    'zte-zxa10-c620-boards.json': ('zte', 82, 54.1, 100),
    'nokia-lightspan-fx-boards.json': ('nokia', 23, 588.5, 120),
    'vsol-v5600x7-boards.json': ('huawei', 38, 232.7, 120),
    'raisecom-iscom6860-boards.json': ('huawei', 38, 232, 120),
    'calix-axos-e7-2-boards.json': ('nokia', 200, 54, 100),
}


def _olt_ports(module):
    """Flatten pack port groups into the primitive names used by board GLBs."""
    aliases = {'gpon': 'sfp', 'sfp+': 'sfp', 'qsfp-dd': 'qsfp'}
    return [(aliases.get(port.get('type'), port.get('type')), port['count'])
            for port in module.get('ports', ())]


for _filename, (_skin, _width, _height, _depth) in _OLT_BOARD_FILES.items():
    with open(os.path.join(_OLT_MODULE_DIR, _filename), encoding='utf-8') as _source:
        for _module_spec in json.load(_source)['modules']:
            _key = _module_spec['part'].lower()
            _category = _module_spec['category']
            _physical = _module_spec.get('physical', {})
            _module_width = _physical.get('width_mm', _width)
            _module_height = _physical.get('height_mm', _height)
            _module_depth = _physical.get('depth_mm', _depth)
            if _category in ('psu', 'fan'):
                MODULE_BUILDERS[_key] = (
                    'fan' if _category == 'fan' else 'psu', _module_width, min(_module_height, 60),
                    min(_module_width, _module_height) * .35 if _category == 'fan' else min(_module_depth, 90), False,
                )
            else:
                MODULE_BUILDERS[_key] = ('board', {
                    'label': _module_spec['part'], 'width': _module_width, 'height': _module_height,
                    'depth': _module_depth, 'ports': _olt_ports(_module_spec), 'skin': _skin,
                })

# MA5800 cards are inserted into the horizontal shelf rows. The earlier
# vertical 38 x 229.9 mm envelope predated the measured X7/X2 row layouts.
MODULE_BUILDERS['h901mpsc'] = ('board', {
    'label': 'H901MPSC', 'width': 154, 'height': 24, 'depth': 120,
    'ports': [('sfp', 4)], 'skin': 'huawei',
})
for _key, _label, _kind, _width, _height, _depth in (
    ('h901pila', 'H901PILA', 'psu', 48, 34, 120),
    ('h901pisa', 'H901PISA', 'psu', 48, 34, 120),
    ('h901pisb', 'H901PISB', 'psu', 48, 34, 120),
    ('h901fmma', 'H901FMMA', 'fan', 90, 34, 14),
    ('h901fmsa', 'H901FMSA', 'fan', 70, 34, 14),
):
    MODULE_BUILDERS[_key] = (_kind, _width, _height, _depth, False)

# The SMCA's console connector is a visual service connector, not a logical
# Ethernet interface. Preserve both official RJ-45 faces without inventing a
# second network port in the module catalog.
MODULE_BUILDERS['iscom6800-smca'] = ('board', {
    'label': 'ISCOM6800-SMCA', 'width': 392, 'height': 25, 'depth': 222,
    'ports': [('rj45', 2)], 'skin': 'huawei',
})

# Server/storage CRPS records are already curated in the pack. One neutral
# CRPS envelope covers the standard hot-swap bay; labels remain in metadata.
with open(os.path.join(_OLT_MODULE_DIR, 'server-storage-psu.json'), encoding='utf-8') as _source:
    for _module_spec in json.load(_source)['modules']:
        MODULE_BUILDERS[_module_spec['part'].lower()] = ('psu', 68, 34, 180, _module_spec.get('feed', 'AC') != 'DC')

# R5a hot-swap parts. The pack verifies part identity and category; neutral
# common envelopes avoid inventing unpublished millimetre dimensions.
for _filename, (_psu_w, _fan_w, _height, _depth) in {
    'edgecore-as7726-psu.json': (68, 36, 33.5, 180),
    'netberg-aurora-psu.json': (68, 36, 34, 180),
    'nvidia-sn5600-psu.json': (68, 36, 50, 220),
    'smartoptics-psu.json': (68, 36, 34, 180),
}.items():
    with open(os.path.join(_OLT_MODULE_DIR, _filename), encoding='utf-8') as _source:
        for _module_spec in json.load(_source)['modules']:
            _kind = _module_spec['category']
            MODULE_BUILDERS[_module_spec['part'].lower()] = (
                _kind, _fan_w if _kind == 'fan' else _psu_w, _height,
                15 if _kind == 'fan' else _depth, _module_spec.get('feed', 'AC') != 'DC',
            )

MODULE_BUILDERS.update({
    'ma5800-x7-blank': ('board', {'label': '', 'width': 342, 'height': 22, 'depth': 5, 'ports': [], 'skin': 'huawei'}),
    'ma5800-x2-blank': ('board', {'label': '', 'width': 342, 'height': 22, 'depth': 5, 'ports': [], 'skin': 'huawei'}),
    'c620-blank': ('board', {'label': '', 'width': 82, 'height': 54.1, 'depth': 5, 'ports': [], 'skin': 'zte'}),
    'lightspan-fx16-blank': ('board', {'label': '', 'width': 23, 'height': 588.5, 'depth': 5, 'ports': [], 'skin': 'nokia'}),
    # RC4 round 3: filler panels for the empty VSOL / Raisecom card rows (slot envelopes from fidelity_spec). VSOL PDX701
    # stays a placeholder: the datasheet publishes no module dimensions (bundle asset_status), so no mesh is built.
    'v5600x7-blank': ('board', {'label': '', 'width': 380, 'height': 20, 'depth': 5, 'ports': [], 'skin': 'vsol'}),
    'iscom6860-blank-svc': ('board', {'label': '', 'width': 392, 'height': 22.5, 'depth': 5, 'ports': [], 'skin': 'raisecom'}),
    'iscom6860-blank-smc': ('board', {'label': '', 'width': 392, 'height': 25, 'depth': 5, 'ports': [], 'skin': 'raisecom'}),
})


def _ebm_module(out, label, width, height, depth, skin='cisco'):
    """External battery module: rack-mount unit inserted below its UPS. Origin = exterior face, body extends +Y."""
    sku = spec.c9300()
    m = fx.Model('ebm', sku)
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height))
    m.box('ear-black', (0, -.5, 0), (width - 10, 1.0, height - 10), skip='+y')  # front bezel, 1 mm proud
    m.box('cavity', (-(width / 2 - 28), -1.05, 0), (.5, .2, height - 16), skip='+y')  # bezel seams
    m.box('cavity', (width / 2 - 28, -1.05, 0), (.5, .2, height - 16), skip='+y')
    fx.led(fx.Plane(m, -1.0, -1), width / 2 - 14, height * .25, 'led-green', r=1.1, proud=.5)
    ear_w = (482.6 - width) / 2
    if ear_w > 2:
        for side in (-1, 1):
            fx.rack_ear(m, side, 0.0, width, ear_w, height, 'ear-black')
    objs = m.finish(fx.make_materials('c9300', skin))
    label_mat = bpy.data.materials.new('ebm-label')
    label_mat.diffuse_color = (.82, .84, .86, 1)
    objs.append(_module_label(label, width, height, label_mat, y_mm=-1.15, z_mm=-height * .12))
    fx.export(objs, out)


def _eaton_9px_ebm_module(out, label, width, height, depth):
    """Exact-envelope Eaton 9PX 72 V VRLA EBM family visual.

    Eaton's current galleries verify the black/silver three-section front:
    perforated removable panels flank a plain central battery door with two
    finger pockets.  The user guide verifies paired battery-power connectors
    and automatic-recognition connectors on the rear.  Their exact rear-panel
    offsets are not published, so those positions remain restrained authored
    cues while the connector inventory and SKU envelopes are vendor-backed.
    """
    sku = spec.c9300()
    asset_id = label.lower()
    m = fx.Model(asset_id, sku)
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height), skip='-y +y')
    front = fx.Panel(m, 0, -1, spec.swatch_uv('psu-body'), width, height,
                     skirt=1.4, chamfer=1.0)
    rear = fx.Panel(m, depth, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.4, chamfer=1.0)

    # Official front: two silver perforated service panels, separated by the
    # full-height black centre door.  Keep a small perimeter reveal around all
    # removable sections, as visible in the product photograph.
    side_w = width * .31
    centre_w = width - 2 * side_w - 8.0
    side_x = (width - side_w) / 2 - 4.0
    logo_plaque_x = side_x + side_w * .08
    _perforated_insert(front, -side_x, 0, side_w, height - 12.0, 18, 9, 1.55)
    _perforated_insert(front, side_x, 0, side_w, height - 12.0, 18, 9, 1.55)
    m.box('psu-body', (0, front.out(.22), 0), (centre_w, .45, height - 12.0), skip=front.back)
    m.box('sticker', (logo_plaque_x, front.out(.54), 0), (48.0, .35, 22.0), skip=front.back)
    # Lightweight authored blue mark on the vendor badge; it is geometry, not
    # copied logo artwork or an embedded image.
    m.box('pull-blue', (logo_plaque_x - 13.0, front.out(.76), 0), (2.4, .18, 13.0), skip=front.back)
    for z, bar_w in ((-5.2, 9.0), (0.0, 7.0), (5.2, 9.0)):
        m.box('pull-blue', (logo_plaque_x - 9.8, front.out(.76), z), (bar_w, .18, 2.1), skip=front.back)
    for side in (-1, 1):
        # Recessed round-ended finger pockets at the battery-door seams.
        m.frustum('rubber', 'rubber', side * (centre_w / 2 - 9.0), front.out(.38), 0,
                  6.3, 5.2, .55, front.side, n=20)

    # Rear service inventory from the Eaton user guide: two power connectors
    # for UPS/EBM daisy chaining and two automatic-recognition connectors.
    for x in (-118.0, 118.0):
        m.box('blank-plate', (x, rear.inn(.30), 0), (78.0, .6, 42.0), skip=rear.back)
        m.box('rubber', (x, rear.out(.22), 0), (58.0, .45, 26.0), skip=rear.back)
        for sx in (-1, 1):
            fx.screw(rear, x + sx * 33.0, 0, r=1.1)
    fx.rj45(rear, -18.0, 0, w=15.5, h=12.0, contacts=False)
    fx.rj45(rear, 18.0, 0, w=15.5, h=12.0, contacts=False)

    for panel in (front, rear):
        m.fill('detail', [panel.outer] + panel.holes, panel.y, panel.side,
               spec.swatch_uv('psu-body'))
        for (x0, z0), (x1, z1) in zip(panel.outer, panel.outer[1:] + panel.outer[:1]):
            dx, dz = x1 - x0, z1 - z0
            m.quad('psu-body', [(x0, panel.y, z0), (x1, panel.y, z1),
                                (x1, panel.inn(panel.skirt), z1),
                                (x0, panel.inn(panel.skirt), z0)],
                   Vector((dz, 0, -dx)))

    ear_w = (482.6 - width) / 2
    for side in (-1, 1):
        fx.rack_ear(m, side, 0.0, width, ear_w, height, 'ear-black')
    for x in (-width / 2 + 7.5, width / 2 - 7.5):
        for z in (-height / 2 + 7.5, height / 2 - 7.5):
            fx.screw(rear, x, z, r=1.2)

    objs = m.finish(fx.make_materials('c9300', 'eaton'))
    rear_labels = _rear_labels((
        ('BATTERY', -118, 29, .00034), ('BATTERY', 118, 29, .00034),
        ('AUTO DETECT', -18, 17, .00027), ('AUTO DETECT', 18, -17, .00027),
    ), f'{asset_id}-rear-labels', color=(.76, .78, .78, 1), y_mm=depth + .08)
    objs.append(rear_labels)
    fx.export(objs, out)


def _cyberpower_72v60a_ebm(out, label, width, height, depth, fixed_dc_cable=False):
    """CyberPower BP/BPE 72 V 60 A EBM from exact official galleries.

    Each exact vendor record verifies the 433 x 88 x 600 mm body, 2U rack
    height, 72 V / 60 A rating, 12 batteries and hot-swappable service.  Their
    own galleries verify the full-width front grille and rear fuse/charger/DC
    connector/breaker layout.  BPE72V60ART2U additionally shows the captive
    DC output lead, modelled as a relaxed service curve rather than a rigid
    straight line.  Internal battery placement is not exposed.
    """
    sku = spec.c9300()
    asset_id = label.lower()
    m = fx.Model(asset_id, sku)
    # Open-ended shell: front and rear are separate physical panels, so their
    # connector/vent openings reveal recess depth rather than a solid box.
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height), skip='-y +y')
    front = fx.Panel(m, 0, -1, spec.swatch_uv('psu-body'), width, height,
                     skirt=1.6, chamfer=1.2)
    rear = fx.Panel(m, depth, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.6, chamfer=1.2)

    # Front: the real removable battery fascia is one uninterrupted bank of
    # horizontal louvres, segmented by slim vertical moulding ribs.
    fx.vent_slots(front, 0, 0, width - 18, height - 14, 18, depth=8.0)
    for x in range(-180, 181, 36):
        m.box('psu-body', (x, front.out(.26), 0), (1.4, .5, height - 14), skip=front.back)
    # Both exact galleries show the Energy Saving Technology plaque at far
    # left and two circular battery-door latches at far right.
    m.box('sticker', (-194.0, front.out(.34), -5.0), (17.0, .45, 24.0), skip=front.back)
    for z in (-20.0, 20.0):
        m.frustum('rubber', 'rubber', 174.0, front.out(.42), z,
                  4.0, 3.5, .36, front.side, n=18)

    # Rear, outside left-to-right: fuse access, charger AC in/out, 125 V / 10 A
    # reset, charger ventilation, DC output cap, DC input cover and main DC
    # breaker.  Rear coordinates are mirrored because the service face points
    # toward +Y in model space.
    fuse_x = 171.0
    m.box('blank-plate', (fuse_x, rear.inn(.35), -4.0), (62.0, .6, 43.0), skip=rear.back)
    for x in (fuse_x - 27, fuse_x + 27):
        fx.screw(rear, x, -4.0, r=1.15)
    fx.iec_c20_inlet(rear, 93.0, 19.0, w=30.0, h=18.0)
    fx.iec_outlet(rear, 93.0, -19.0, 'c13')
    m.frustum('led-red', 'led-red', 58.0, rear.inn(.35), 20.0,
              4.2, 3.8, .35, rear.side, n=16)

    # Dense perforated charger/fan aperture, dark like the production plate.
    vent_outer = fx.rect_poly(6.0, 0, 76.0, 66.0, chamfer=1.0)
    rear.hole(vent_outer)
    vent_top, vent_back = rear.inn(.15), rear.inn(4.0)
    vent_holes = []
    for row in range(10):
        for col in range(12):
            xx = 6.0 + (col - 5.5) * 5.2
            zz = (row - 4.5) * 5.5
            vent_holes.append(fx.circle_poly(xx, zz, 1.25, 8))
    m.fill('detail', [vent_outer] + vent_holes, vent_top, rear.side,
           spec.swatch_uv('psu-body'))
    m.wall('cavity-wall', vent_outer, rear.y, vent_back, inward=False)
    for hole in vent_holes:
        m.wall('cavity-wall', hole, vent_top, vent_back, inward=True)
    m.fill('detail', [vent_outer], vent_back, rear.side, spec.swatch_uv('cavity'))

    # 72 V output grommet and protected 72 V input connector.  The BPE exact
    # rear view shows a captive lead; BP is kept capped per its own gallery.
    m.frustum('rubber', 'rubber', -66.0, rear.inn(.45), 19.0,
              9.0, 8.2, .45, rear.side, n=20)
    m.box('blank-plate', (-70.0, rear.inn(.35), -20.0), (78.0, .6, 25.0), skip=rear.back)
    for x in (-103.0, -37.0):
        fx.screw(rear, x, -20.0, r=1.15)
    fx.breaker(rear, -181.0, 0, 27.0, 58.0)

    # Emit both sheet-metal faces through the shared palette; this avoids
    # sampling unrelated host artwork while retaining all true recesses.
    for panel in (front, rear):
        m.fill('detail', [panel.outer] + panel.holes, panel.y, panel.side,
               spec.swatch_uv('psu-body'))
        for (x0, z0), (x1, z1) in zip(panel.outer, panel.outer[1:] + panel.outer[:1]):
            dx, dz = x1 - x0, z1 - z0
            m.quad('psu-body', [(x0, panel.y, z0), (x1, panel.y, z1),
                                (x1, panel.inn(panel.skirt), z1),
                                (x0, panel.inn(panel.skirt), z0)],
                   Vector((dz, 0, -dx)))

    ear_w = (482.6 - width) / 2
    for side in (-1, 1):
        fx.rack_ear(m, side, 0.0, width, ear_w, height, 'ear-black')
    for x in (-width / 2 + 7.5, width / 2 - 7.5):
        for z in (-height / 2 + 7.5, height / 2 - 7.5):
            fx.screw(rear, x, z, r=1.25)

    if fixed_dc_cable:
        # The connector rests naturally in front of the charger grille in the
        # official image.  Its cable geometry is added below as a smooth curve.
        m.box('rubber', (-4.0, depth + 23.0, 2.0), (34.0, 22.0, 24.0))
        m.box('led-green', (13.8, depth + 23.0, 7.0), (3.0, 17.0, 8.0))
        m.box('led-red', (13.8, depth + 23.0, -6.5), (3.0, 17.0, 8.0))

    mats = fx.make_materials('c9300', 'cyberpower')
    objs = m.finish(mats)
    if fixed_dc_cable:
        cable_data = bpy.data.curves.new(f'{asset_id}-captive-dc-lead', 'CURVE')
        cable_data.dimensions = '3D'
        cable_data.resolution_u = 5
        cable_data.bevel_depth = .0052
        cable_data.bevel_resolution = 3
        spline = cable_data.splines.new('BEZIER')
        spline.bezier_points.add(3)
        for point, co in zip(spline.bezier_points, (
                (-.066, depth * .001 + .001, .019),
                (-.060, depth * .001 + .042, .034),
                (-.016, depth * .001 + .052, .030),
                (-.004, depth * .001 + .034, .014))):
            point.co = co
            point.handle_left_type = 'AUTO'
            point.handle_right_type = 'AUTO'
        cable_mat = bpy.data.materials.new(f'{asset_id}-cable-rubber')
        cable_mat.use_nodes = True
        cable_bsdf = cable_mat.node_tree.nodes['Principled BSDF']
        cable_bsdf.inputs['Base Color'].default_value = (.008, .009, .011, 1)
        cable_bsdf.inputs['Roughness'].default_value = .78
        cable_data.materials.append(cable_mat)
        cable = bpy.data.objects.new(f'{asset_id}-captive-dc-lead', cable_data)
        bpy.context.scene.collection.objects.link(cable)
        objs.append(cable)

    front_ink = bpy.data.materials.new(f'{asset_id}-front-label')
    front_ink.diffuse_color = (.78, .80, .80, 1)
    front_label = _module_label(label, width, height, front_ink, y_mm=-.08, z_mm=-31.0)
    front_label.location.x = .165
    objs.append(front_label)
    eco_ink = bpy.data.materials.new(f'{asset_id}-energy-label')
    eco_ink.diffuse_color = (.025, .027, .03, 1)
    eco_label = _module_label('ENERGY', 17.0, 24.0, eco_ink, y_mm=-.80, z_mm=-5.0)
    eco_label.location.x = -.194
    objs.append(eco_label)
    rear_labels = _rear_labels((
        ('FUSE', 171, 24, .00034), ('AC INPUT', 93, 33, .00029),
        ('AC OUTPUT', 93, -33, .00029), ('125V 10A', 58, 31, .00027),
        ('BATTERY OUTPUT 72V', -66, 33, .00028),
        ('BATTERY INPUT 72V', -70, -35, .00028),
        ('DC BREAKER', -181, 34, .00029), ('ON', -181, 26, .00025),
        ('OFF', -181, -31, .00025),
    ), f'{asset_id}-rear-labels', color=(.76, .78, .78, 1), y_mm=depth + .08)
    objs.append(rear_labels)
    fx.export(objs, out)


def _rect_module(out, label, width, height, depth, skin='cisco'):
    """-48 V rectifier: vented front, power/protection/alarm LEDs and a bottom pull handle."""
    sku = spec.c9300()
    m = fx.Model('rect', sku)
    # RC4 round 3: a board's faceplate sits 2.75 mm into the slot so its ejector levers can stand proud of it while the
    # module still ends at the slot face (y = -0.1, the published envelope); a filler panel stays flush.
    filler = not label
    rec = 0.0 if filler else 2.75
    panel = fx.Panel(m, -.1 + rec, -1, spec.swatch_uv('psu-body'), width, height, skirt=2, chamfer=.7)
    m.box('psu-body', (0, (depth + rec) / 2, 0), (width, depth - rec, height), skip='-y')
    tall = height > 100
    fx.vent_slots(panel, 0, 6 if tall else -3, width - 16, 56 if tall else height * .45, 9)
    for x, sw in zip((-20, 0, 20), ('led-green', 'led-amber', 'led-red')):
        fx.led(panel, x, height / 2 - (13 if tall else 6), sw, r=1.4 if tall else 1.0, proud=.5)
    if tall:  # a 1U-class rectifier has no room for the bottom pull handle
        m.box('psu-handle', (0, -1.5, -height / 2 + 14), (width - 22, 3.0, 5.0), skip='+y')
    panel.build()
    objs = m.finish(fx.make_materials('c9300', skin))
    label_mat = bpy.data.materials.new('rect-label')
    label_mat.diffuse_color = (.82, .84, .86, 1)
    objs.append(_module_label(label, width, height, label_mat, y_mm=-.25, z_mm=-height * .24))
    fx.export(objs, out)


def _vertiv_esure_module(out, label, width, height, depth, label_swatch='led-green', light_legend=False):
    """Vertiv eSure R48/I230 cartridge from the exact product datasheets.

    Vertiv publishes the envelope and an unobstructed three-quarter product
    photograph for both exact orderable SKUs.  The two modules share the same
    84.5 x 41 mm service face but use different verified depths.  The source
    image verifies a left legend field, three vertical indicators, a large
    right-hand fan with concentric grille, quarter-turn fastener and side
    release rail.  Exact offsets are not dimensioned, so they remain authored
    visual cues inside the verified overall envelope.
    """
    sku = spec.c9300()
    asset_id = label.lower()
    m = fx.Model(asset_id, sku)

    # Raw zinc/aluminium cartridge with a dark moulded front.  Keep front at
    # y=0 so it seats naturally on the host module anchor and extends inward.
    body_front = 2.4
    front_relief = 4.0
    body_back = depth - front_relief
    m.box('nickel', (0, (body_back + body_front) / 2, 0),
          (width - 3.0, body_back - body_front, height - 2.0), skip='-y')
    panel = fx.Panel(m, 0, -1, spec.swatch_uv('psu-body'), width, height,
                     skirt=2.4, chamfer=1.1)

    # The large intake occupies the right half of the face.  fan_tray creates
    # a recessed opening, seven blades, hub, rings and cross grille rather than
    # painting a flat vent texture.
    fx.fan_tray(panel, 19.4, 0.5, w=38.0, h=38.0, r=17.2, blades=7)

    # Left legend field and the three documented Normal / Alarm / Failure LEDs.
    m.box('sticker' if light_legend else 'blank-plate',
          (-21.5, -1.15, 0), (36.0, 1.6, 36.0), skip='+y')
    for z, sw in ((4.5, 'led-green'), (-1.0, 'led-amber'), (-6.5, 'led-red')):
        m.frustum(sw, sw, -31.0, -1.98, z, .85, .62, .45, -1, n=10)

    # Fastener and narrow release rail visible at the outside-right edge.
    m.frustum('nickel', 'nickel', 39.1, -2.0, 7.6, 3.1, 2.7, 1.0, -1, n=18)
    m.box('psu-handle', (40.1, -2.0, -8.0), (3.3, 4.0, 15.5), skip='+y')
    for z in (-15.2, 15.2):
        fx.screw(panel, 39.5, z, r=.9)

    # Shallow top intake visible immediately behind the front fan housing.
    m.box('cavity', (19.0, 10.0, height / 2 - .3),
          (25.0, 16.0, .6), skip='-z')
    for x in (8.0, 14.0, 20.0, 26.0, 32.0):
        m.box('fan-grille', (x, 10.0, height / 2 + .05),
              (1.0, 16.0, .35), skip='-z')

    if label_swatch == 'led-green':
        m.box('led-green', (-21.5, -2.05, -14.7), (32.0, .65, 5.2), skip='+y')
    else:
        m.box('rubber', (-21.5, -2.05, -14.7), (32.0, .65, 5.2), skip='+y')

    panel.build()
    mats = fx.make_materials('c9300', 'cisco')
    objs = m.finish(mats)

    pale = bpy.data.materials.new(f'{asset_id}-legend')
    pale.diffuse_color = ((.22, .23, .24, 1) if light_legend else (.82, .84, .84, 1))
    pale.use_nodes = True
    pale.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = pale.diffuse_color
    pale.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = .72
    brand = _module_label('VERTIV', 31.0, 8.0, pale, y_mm=-2.75, z_mm=12.0)
    brand.location.x = -.0215
    objs.append(brand)

    # R48 uses the photographed green SKU strip; I230 uses a black strip with
    # light copy.  Both are separate authored labels, not copied artwork.
    mlabel = bpy.data.materials.new(f'{asset_id}-sku-label')
    if label_swatch == 'led-green':
        mlabel.diffuse_color = (.02, .035, .02, 1)
    else:
        mlabel.diffuse_color = (.82, .84, .84, 1)
    mlabel.use_nodes = True
    mlabel.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = mlabel.diffuse_color
    mlabel.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = .72
    model = _module_label(label, 29.0, 5.0, mlabel, y_mm=-2.75, z_mm=-14.6)
    model.location.x = -.0215
    objs.append(model)
    fx.export(objs, out)


def _delta_dpr2900b_module(out, label, width, height, depth, skin='delta'):
    """Delta DPR 2900B EnergE rectifier from the official product photograph.

    The 125.5 x 41 x 269.9 mm envelope is the vendor-published outline.  The
    official image verifies the black rounded fascia, long horizontal intake,
    top pull handle, two side latches and three lower status indicators.  Small
    offsets are visual approximations because Delta does not publish a front
    mechanical drawing.
    """
    sku = spec.c9300()
    m = fx.Model('delta-dpr2900b', sku)
    # The aluminium cartridge is deliberately brighter than a generic network
    # PSU; only the removable front is black polymer.
    # Published depth includes the front handle/latch protrusion.  Reserve that
    # 7.4 mm at the front so the exported overall envelope stays 269.9 mm.
    front_relief = 7.4
    body_depth = depth - front_relief
    m.box('nickel', (0, body_depth / 2, 0), (width, body_depth, height), skip='-y')
    panel = fx.Panel(m, -.15, -1, spec.swatch_uv('psu-body'), width, height, skirt=2.2, chamfer=1.7)

    # Recessed horizontal air intake.  It occupies the left/centre of the face
    # in Delta's current official gallery, leaving the EnergE/latch wing clear.
    fx.vent_slots(panel, -13.5, 1.0, 84.0, 27.0, 9)
    # Asymmetric latch/release blocks and shallow centre spine.
    m.box('psu-handle', (-56.0, -1.7, 3.0), (8.0, 3.0, 23.0), skip='+y')
    m.box('psu-handle', (53.0, -1.7, 3.0), (14.0, 3.0, 29.0), skip='+y')
    m.box('blank-plate', (35.5, -1.15, 3.0), (4.0, 1.2, 29.0), skip='+y')
    for x in (-56.0, 53.0):
        m.frustum('button', 'jack-plastic', x, -3.0, 4.5, 2.6, 2.1, .8, -1, n=10)

    # Fold-down top pull handle visible above the fascia in the product photo.
    m.box('psu-handle', (-13.0, -4.2, 18.2), (76.0, 6.0, 3.0), skip='+y')
    for x in (-50.0, 24.0):
        m.box('psu-handle', (x, -3.2, 15.3), (3.0, 4.0, 7.0), skip='+y')

    # PWR / NL / COM status row, kept small enough to remain physical cues at
    # rack scale rather than decorative copy of the vendor artwork.
    for x, sw in zip((14.0, 30.0, 46.0), ('led-green', 'led-off', 'led-off')):
        fx.led(panel, x, -13.0, sw, r=1.15, proud=.5)
    panel.build()

    mats = fx.make_materials('c9300', skin)
    objs = m.finish(mats)
    pale = bpy.data.materials.new('dpr-model-label')
    pale.diffuse_color = (.78, .80, .82, 1)
    model_label = _module_label(label, width, height, pale, y_mm=-3.35, z_mm=-15.5)
    model_label.location.x = -.032
    amber = bpy.data.materials.new('dpr-energe-label')
    amber.diffuse_color = (1.0, .72, .08, 1)
    energe = _module_label('EnergE', width, height, amber, y_mm=-3.35, z_mm=12.0)
    energe.location.x = .049
    objs.extend((model_label, energe))
    fx.export(objs, out)


def _nmc_module(out, width, height, depth, ports, skin='cisco'):
    """Network management card seated in a rear slot. Origin = exterior face, body extends -Y."""
    sku = spec.c9300()
    m = fx.Model('nmc', sku)
    panel = fx.Panel(m, .1, 1, spec.swatch_uv('psu-body'), width, height, skirt=2, chamfer=.5)
    m.box('psu-body', (0, -depth / 2, 0), (width, depth, height), skip='+y')
    for kind, x, z in ports:
        if kind == 'rj45':
            fx.rj45(panel, x, z, leds=('led-green', 'led-off'))
        elif kind == 'rj45n':
            fx.rj45(panel, x, z)
        elif kind == 'micro':
            fx.micro_usb(panel, x, z)
        elif kind == 'led':
            fx.led(panel, x, z, 'led-green', r=.8, proud=.3)
        else:
            fx.socket(panel, x, z, 8, 6, depth=4)
    panel.build()
    fx.export(m.finish(fx.make_materials('c9300', skin)), out)


def _network_m3_module(out, width, height, depth):
    """Open-PCB Eaton NETWORK-M3 Mini-Slot card from the official gallery.

    Current Eaton data verifies the 132 x 66 x 41 mm product envelope. The
    gallery verifies the face inventory (GbE, vertical USB-A AUX, restart,
    ON/BOOT indicators and micro-USB settings) plus the exposed PCB/card-edge
    construction. Component placements behind the face remain authored cues.
    """
    sku = spec.c9300()
    m = fx.Model('network-m3', sku)

    # Mini-Slot cards are exposed PCBs, not enclosed black boxes. The board
    # runs into the host along -Y; the exterior service face points +Y.
    board_depth = depth - 1.2
    board_z = -5.0
    m.box('pcb-green', (0, -board_depth / 2, board_z), (width - 8, board_depth, 1.6))
    # Representative controller/flash/passive packages visible in Eaton's
    # oblique photos. They communicate board density without inventing IC IDs.
    for x, y, w, d, h in ((-15, -38, 15, 19, 3.2), (10, -42, 14, 17, 3.0),
                           (-18, -76, 12, 15, 2.6), (12, -83, 18, 12, 2.4)):
        m.box('jack-plastic', (x, y, board_z + 1.6), (w, d, h))
    for x in (-24, -16, -8, 0, 8, 16, 24):
        m.box('contact-gold', (x, -depth + 4.3, board_z), (4.2, 7.2, 1.9))
    for x in (14, 20, 26):
        m.box('contact-gold', (x, -24, 6.0), (1.1, 1.1, 9.0))

    panel = fx.Panel(m, 0, 1, spec.swatch_uv('psu-body'), width, height - .04,
                     skirt=1.2, chamfer=0)
    # The production plate is stepped around the lower EATON and serial-label
    # tabs. Coordinates are mirrored in model space because this is a rear
    # panel viewed from outside (+Y).
    face_screen = [(-32, 12.5), (32, 12.5), (32, -9.5), (29, -9.5),
                   (29, -17.0), (7, -17.0), (7, -9.5), (-10, -9.5),
                   (-10, -16.0), (-32, -16.0)]
    panel.outer = fx.ccw([(-x, z) for x, z in face_screen])
    fx.rj45(panel, 22.5, 2.0, leds=('led-green', 'led-amber'))
    # AUX is a portrait USB-A socket on the production face.
    fx.socket(panel, 7.0, 2.0, 7.2, 13.2, ring='nickel', depth=6.0)
    m.box('usb-black', (7.0, panel.inn(4.9), 2.0), (4.2, 2.0, 9.0), skip=panel.back)
    fx.button(panel, -5.0, 1.5, 1.8)
    fx.led(panel, -14.0, -3.0, 'led-green', r=1.0, proud=.4)
    fx.led(panel, -20.0, -3.0, 'led-off', r=1.0, proud=.4)
    fx.micro_usb(panel, -28.0, 1.0, 7.0, 3.2)

    # Emit the face through the palette instead of sampling a host face atlas.
    m.fill('detail', [panel.outer] + panel.holes, panel.y, panel.side, spec.swatch_uv('psu-body'))
    for (x0, z0), (x1, z1) in zip(panel.outer, panel.outer[1:] + panel.outer[:1]):
        dx, dz = x1 - x0, z1 - z0
        m.quad('psu-body', [(x0, panel.y, z0), (x1, panel.y, z1),
                            (x1, panel.inn(panel.skirt), z1), (x0, panel.inn(panel.skirt), z0)],
               Vector((dz, 0, -dx)))

    # Two diagonal mounting ears are visible in every official product view;
    # keep them inside the published W/H envelope.
    for x, z in ((27.5, 16.48), (-27.5, -16.48)):
        m.box('nickel', (x, -.35, z), (9.0, .7, 7.96))
        m.frustum('nickel-dark', 'cavity', x, .02, z, 2.3, 2.3, .12, 1, n=16)

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels((
        ('NETWORK-M3', 22.5, 9.6, .00044), ('AUX', 7.0, -7.1, .00048),
        ('RESTART', -5.0, -4.8, .00036), ('ON', -14.0, -7.0, .00038),
        ('BOOT', -20.0, -7.0, .00034), ('SETTINGS', -28.0, -4.8, .00030),
        ('EATON', 21.0, -13.0, .00105),
    ), 'network-m3-silkscreen'))
    fx.export(objs, out)


def _ap9641_module(out, width, height, depth):
    """Open-PCB APC AP9641 NMC3 EM SmartSlot card from Schneider imagery."""
    sku = spec.c9300()
    m = fx.Model('ap9641', sku)

    # The board sits high behind the service face in the official top-front
    # gallery view. Component shapes are visual-density cues, never IC claims.
    board_z = 17.5
    board_w = 78.0
    board_depth = depth - 1.2
    m.box('pcb-green', (0, -board_depth / 2, board_z), (board_w, board_depth, 1.6))
    for x, y, w, d, h in ((-20, -34, 13, 14, 3.0), (4, -39, 16, 15, 3.4),
                           (24, -58, 11, 12, 2.5), (-8, -76, 15, 13, 2.7)):
        m.box('jack-plastic', (x, y, board_z + 2.0), (w, d, h))
    # SmartSlot edge contacts and the orange UIO/power header visible at rear.
    for x in (-29, -23, -17, -11, -5, 1):
        m.box('contact-gold', (x, -depth + 4.1, board_z), (3.6, 7.0, 1.9))
    m.frustum('led-amber', 'contact-gold', 27, -depth + 20, board_z + 1.0,
              6.0, 6.0, 2.2, 1, n=16)
    for x, z in ((-3, board_z + 5.5), (3, board_z + 5.5),
                 (-3, board_z - 1.5), (3, board_z - 1.5)):
        m.frustum('cavity-wall', 'contact-gold', x + 27, -depth + 17.7, z,
                  1.1, 1.1, .2, -1, n=10)

    panel = fx.Panel(m, 0, 1, spec.swatch_uv('psu-body'), width, 27.0,
                     skirt=1.2, chamfer=1.8)
    # Coordinates are mirrored because this service face points toward +Y.
    # Seen from outside: stacked USB, two UIOs, console/reset/LEDs, then GbE.
    fx.usb_a(panel, 39.0, 4.0, w=12.5, h=5.4, tongue='usb-white')
    fx.usb_a(panel, 39.0, -3.4, w=12.5, h=5.4, tongue='usb-white')
    fx.socket(panel, 18.0, .2, 14.0, 8.3, depth=7.0)
    fx.socket(panel, 3.0, .2, 14.0, 8.3, depth=7.0)
    fx.micro_usb(panel, -14.0, -.3, 7.0, 3.2)
    fx.button(panel, -24.0, 3.8, 1.6)
    fx.led(panel, -24.0, -3.8, 'led-green', r=.9, proud=.35)
    fx.rj45(panel, -40.0, .5, leds=('led-green', 'led-amber'))
    panel.build()

    # Green status light pipes and elongated SmartSlot retaining openings.
    for x in (-54.0, 54.0):
        m.box('led-green', (x, .32, 0), (2.1, .25, 10.0))
        m.box('nickel', (x + (3.5 if x < 0 else -3.5), -.30, 0), (6.2, .6, 8.0))
        m.box('cavity', (x + (3.5 if x < 0 else -3.5), .04, 0), (4.8, .2, 3.2))

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels((
        ('USB', 39.0, 10.2, .00043), ('1', 31.7, 4.0, .00032),
        ('2', 31.7, -3.4, .00032), ('UNIVERSAL I/O', 10.5, -9.6, .00034),
        ('CONSOLE', -14.0, -7.0, .00030), ('RESET', -24.0, 8.3, .00030),
        ('NETWORK', -40.0, 9.6, .00038), ('AP9641 NMC3', 0, 10.2, .00048),
        ('APC', 49.0, -9.6, .00062),
    ), 'ap9641-silkscreen', color=(.72, .84, .76, 1)))
    fx.export(objs, out)


def _rdu120_module(out, width, height, depth):
    """Vertiv Liebert IntelliSlot RDU120 from the current official gallery."""
    sku = spec.c9300()
    m = fx.Model('rdu120', sku)

    # Official physical data: 75.5 x 132 x 37 mm. The exposed green PCB and
    # rear edge connector are gallery-verified; individual IC identities are
    # intentionally not asserted.
    board_z = 7.0
    board_depth = depth - 2.5
    m.box('pcb-green', (0, -(1.5 + board_depth / 2), board_z),
          (width - 8.0, board_depth, 1.6))
    for x, y, w, d, h in ((-16, -35, 13, 17, 3.1), (10, -42, 16, 15, 3.3),
                           (-12, -73, 11, 14, 2.7), (17, -88, 14, 12, 2.5)):
        m.box('jack-plastic', (x, y, board_z + 2.0), (w, d, h))
    for x in (-28, -22, -16, -10, -4, 2, 8, 14, 20, 26):
        m.box('contact-gold', (x, -depth + 4.0, board_z), (3.5, 7.0, 1.9))

    panel = fx.Panel(m, 0, 1, spec.swatch_uv('psu-body'), width, height,
                     skirt=1.2, chamfer=2.2)
    # Rear-facing geometry is mirrored in X. Official outside view, left to
    # right: shared RS-232/485, Ethernet, sensor; USB-C sits above the serial.
    fx.rj45(panel, 22.0, -1.5, w=11.2, h=9.0, contacts=False)
    fx.rj45(panel, 0, -1.5, leds=('led-green', 'led-amber'))
    fx.rj45(panel, -22.0, -1.5, w=10.3, h=8.4, contacts=False)
    fx.usb_c(panel, 10.0, 9.2, w=8.5, h=3.6)
    fx.led(panel, -8.5, 9.1, 'led-green', r=.85, proud=.35)
    fx.reset_pinhole(panel, -15.0, 9.1, r=.65)
    # Diagonal screw holes are the strongest RDU120 face silhouette cue.
    fx.reset_pinhole(panel, 31.0, 12.0, r=1.7)
    fx.reset_pinhole(panel, -31.0, -12.0, r=1.7)
    panel.build()

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels((
        ('RDU120', 0, 15.0, .00062), ('232', 27.0, -11.0, .00034),
        ('485', 17.0, -11.0, .00034), ('ACTIVITY', 4.0, -11.0, .00027),
        ('LINK', -5.0, -11.0, .00030), ('SENSOR', -22.0, -11.0, .00030),
        ('USB-C', 10.0, 13.0, .00028), ('VERTIV', -24.0, 14.0, .00050),
    ), 'rdu120-silkscreen', color=(.84, .86, .84, 1)))
    fx.export(objs, out)


def _rmcard205_module(out, width, height, depth):
    """CyberPower RMCARD205 open-PCB card from the official product gallery.

    CyberPower publishes the 54 x 36.1 x 76.5 mm envelope.  The gallery shows
    the two-port dark face, diagonal captive-screw ears, exposed dark-blue PCB,
    coin cell and rear edge connector.  Small packages are proportional visual
    cues only; no component identity is asserted.
    """
    sku = spec.c9300()
    m = fx.Model('rmcard205', sku)

    # The production card is an exposed PCB.  Its board occupies the upper
    # half of the face opening and stops just short of the published envelope.
    board_z = 7.2
    board_depth = depth - 2.2
    m.box('cavity-wall', (0, -(1.1 + board_depth / 2), board_z),
          (width - 13.0, board_depth, 1.6))
    # Blue solder-mask cues along the board perimeter and between packages.
    for x in (-19.5, 19.5):
        m.box('console-blue', (x, -37.8, board_z + .05), (.7, board_depth - 3.0, 1.72))
    m.box('console-blue', (0, -73.0, board_z + .05), (39.7, .7, 1.72))

    # Controller, memory and passives visible as massing in the product view.
    for x, y, w, d, h in ((-13, -20, 9, 11, 2.2), (13, -23, 12, 13, 2.8),
                           (-14, -53, 10, 12, 2.5), (13, -57, 11, 10, 2.3)):
        m.box('jack-plastic', (x, y, board_z + 1.4), (w, d, h))
    for x, y in ((-18, -31), (-12, -31), (14, -40), (18, -40), (-16, -65)):
        m.box('contact-gold', (x, y, board_z + 1.2), (1.1, 2.5, .8))

    # Large CR-style backup cell is the card's most recognisable top cue.
    cell_x, cell_y, cell_r, cell_h = -3.5, -45.5, 10.7, 3.0
    ring = [(cell_x + cell_r * math.cos(2 * math.pi * i / 24),
             cell_y + cell_r * math.sin(2 * math.pi * i / 24)) for i in range(24)]
    z0, z1 = board_z + .8, board_z + .8 + cell_h
    for i in range(24):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % 24]
        m.quad('nickel-dark', [(x0, y0, z0), (x1, y1, z0),
                               (x1, y1, z1), (x0, y0, z1)])
    m.face('detail', [(x, y, z1) for x, y in ring], spec.swatch_uv('nickel'),
           Vector((0, 0, 1)))
    m.box('jack-plastic', (cell_x, cell_y - cell_r - 1.0, z1 - .4),
          (15.0, 2.0, 1.8))

    # Rear connector/fingers stay within the 76.5 mm published depth.
    for x in (-16, -11, -6, -1, 4, 9, 14):
        m.box('contact-gold', (x, -depth + 3.4, board_z), (3.0, 5.8, 1.9))
    m.box('jack-plastic', (18.0, -depth + 10.0, board_z + 2.0),
          (4.0, 13.0, 5.0))

    # Official face: Universal jack on the outside-left, Ethernet on the
    # outside-right, with Link and Tx/Rx lamps directly beneath Ethernet.
    # Rear-facing geometry is mirrored in X inside this coordinate system.
    face_h = 27.0
    panel = fx.Panel(m, 0, 1, spec.swatch_uv('psu-body'), width, face_h,
                     skirt=1.2, chamfer=1.0)
    fx.rj45(panel, 13.3, 1.0, w=15.5, h=12.0, contacts=False)
    fx.rj45(panel, -6.8, 1.0, w=15.5, h=12.0,
            leds=('led-green', 'led-green'), contacts=True)
    panel.build()

    # The main plate plus diagonal round ears define the 36.1 mm total height.
    for x, z in ((6.0, 13.15), (-19.0, -13.15)):
        m.frustum('psu-body', 'psu-body', x, -1.1, z, 4.9, 4.9, 1.1, 1, n=20)
        m.frustum('nickel-dark', 'cavity', x, .01, z, 2.0, 2.0, .12, 1, n=16)

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels((
        ('RMCARD205', 15.0, 10.7, .00044),
        ('UNIVERSAL', 13.3, -8.0, .00031),
        ('LINK', -10.3, -8.0, .00028),
        ('TX/RX', -3.2, -8.0, .00027),
        ('CyberPower', -4.0, -11.4, .00055),
    ), 'rmcard205-silkscreen', color=(.88, .88, .86, 1)))
    fx.export(objs, out)


def _huawei_pm30k_module(out, width, height, depth):
    """Huawei PM30K-V4S / BOM 02312TMX exact-envelope power module.

    Huawei publishes the 442 x 86 x 620 mm (W x H x D) envelope, sub-21 kg
    mass, 30 kVA / 30 kW rating and the service inventory: positioning lock,
    green/yellow/red indicators, ready switch, rear output port and rear input
    port.  The manufacturer figure and same-generation module imagery support
    the ventilated face and two pull handles. Fan count and all offsets below
    are restrained authored cues because Huawei does not publish a dimensioned
    fascia drawing. Origin = cabinet face; the module extends into +Y.
    """
    sku = spec.c9300()
    m = fx.Model('huawei-pm30k-v4s', sku)

    # Keep the cabinet insertion envelope exact; the front and rear service
    # plates close an otherwise open sheet-metal shell.
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height), skip='-y +y')
    front = fx.Panel(m, .35, -1, spec.swatch_uv('psu-body'), width, height,
                     skirt=1.6, chamfer=1.0)
    rear = fx.Panel(m, depth - .35, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.6, chamfer=1.0)

    # The 2U face is dominated by three guarded intakes.  A narrow control
    # strip at left carries the exact manual-listed lock, indicators and ready
    # switch; the service handles remain inside the published 442 mm width.
    for x in (-75.0, 27.0, 129.0):
        fx.fan_tray(front, x, 0, 88.0, 72.0, r=31.5, blades=7)
    control_x = -166.0
    m.box('blank-plate', (control_x, front.inn(.42), 0), (47.0, .7, 72.0), skip=front.back)
    m.frustum('nickel-dark', 'rubber', control_x, front.out(.05), 22.0,
              8.0, 7.0, .35, front.side, n=20)
    for z, sw in ((6.0, 'led-green'), (-2.0, 'led-amber'), (-10.0, 'led-red')):
        fx.led(front, control_x, z, sw, r=1.7, proud=.3)
    fx.button(front, control_x, -24.0, 3.0)

    # Two folded pull handles frame the removable module without implying rack
    # ears: this FRU slides into a cabinet bay rather than a standard 19-in rack.
    for x in (-209.0, 209.0):
        m.box('psu-handle', (x, 3.8, 0), (8.0, 7.0, 61.0))
        for z in (-29.0, 29.0):
            m.box('nickel-dark', (x, 2.0, z), (12.0, 4.0, 5.0))

    # Rear connector inventory follows Huawei's Figure 2-9.  Connector shapes
    # communicate separate high-current input/output interfaces; exact mating
    # hardware and offsets are not asserted.
    for x, label in ((-105.0, 'OUTPUT'), (105.0, 'INPUT')):
        m.box('blank-plate', (x, rear.inn(.55), 0), (132.0, .8, 58.0), skip=rear.back)
        for sx in (-1, 1):
            for z in (-15.0, 15.0):
                m.frustum('cavity-wall', 'contact-gold', x + sx * 31.0,
                          rear.out(.02), z, 5.2, 4.8, .22, rear.side, n=16)
        for sx in (-1, 1):
            fx.screw(rear, x + sx * 56.0, 0, r=1.25)

    # Emit both faces through the shared material palette instead of sampling
    # unrelated chassis artwork.
    for panel in (front, rear):
        m.fill('detail', [panel.outer] + panel.holes, panel.y, panel.side,
               spec.swatch_uv('psu-body'))
        for (x0, z0), (x1, z1) in zip(panel.outer, panel.outer[1:] + panel.outer[:1]):
            dx, dz = x1 - x0, z1 - z0
            m.quad('psu-body', [(x0, panel.y, z0), (x1, panel.y, z1),
                                (x1, panel.inn(panel.skirt), z1),
                                (x0, panel.inn(panel.skirt), z0)],
                   Vector((dz, 0, -dx)))

    mats = fx.make_materials('c9300', 'huawei')
    objs = m.finish(mats)
    label_mat = bpy.data.materials.new('huawei-pm30k-label')
    label_mat.diffuse_color = (.86, .87, .88, 1)
    objs.append(_module_label('PM30K-V4S  30 kVA', width, height, label_mat,
                              y_mm=-.09, z_mm=-35.0))
    objs.append(_rear_labels((
        ('OUTPUT', -105.0, 34.0, .00046), ('INPUT', 105.0, 34.0, .00046),
        ('02312TMX', 0, -35.0, .00048),
    ), 'huawei-pm30k-rear-labels', y_mm=depth - .08))
    fx.export(objs, out)


def _delta_dph20_module(out, width, height, depth):
    """Delta Modulon DPH Gen2 20 kW module, SKU 3915102002-S.

    The exact-SKU listing supplies the 445 x 88 x 576 mm envelope while
    Delta's current family page supplies 2U, 20 kW, 18 kg and hot-swap facts.
    Delta's official front/rear photographs establish the three-fan face,
    end handles, left control strip, perforated rear and connector grouping.
    Individual hole and connector offsets are authored visual cues because no
    dimensioned service drawing is public. Origin = cabinet face; +Y is depth.
    """
    sku = spec.c9300()
    m = fx.Model('delta-dph-gen2-20kw-3915102002-s', sku)

    # Preserve the exact insertion envelope. The pale sheet-metal cover seen
    # in Delta's photos is represented by the vendor skin; service features
    # use the shared low-draw-call material atlas.
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height), skip='-y +y')
    front = fx.Panel(m, .35, -1, spec.swatch_uv('nickel'), width, height,
                     skirt=1.8, chamfer=1.0)
    rear = fx.Panel(m, depth - .35, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.8, chamfer=1.0)

    # The official face is a continuous dark airflow field with three large
    # circular fans. A narrow control strip and green status lamp sit at left.
    for x in (-74.0, 27.0, 128.0):
        fx.fan_tray(front, x, 0, 94.0, 74.0, r=32.0, blades=7)
    control_x = -173.0
    m.box('blank-plate', (control_x, front.inn(.45), 0), (48.0, .8, 74.0), skip=front.back)
    fx.led(front, control_x, 19.0, 'led-green', r=1.8, proud=.3)
    fx.button(front, control_x, -3.0, 3.2)
    m.frustum('nickel-dark', 'rubber', control_x, front.out(.03), -22.0,
              7.2, 6.5, .28, front.side, n=18)

    # Folded black handles occupy the narrow metal rails at each edge. They
    # stay inside the published 445 mm width and do not imply separate ears.
    for x in (-211.0, 211.0):
        m.box('psu-handle', (x, 3.8, 0), (8.0, 7.0, 62.0))
        for z in (-30.0, 30.0):
            m.box('nickel-dark', (x, 2.0, z), (13.0, 4.0, 5.0))

    # Rear photo: broad perforated cage, two high-current multipin blocks and
    # a compact central bank with orange/green/blue keyed contact sections.
    for row, z in enumerate((-30.0, -20.0, -10.0, 0.0, 10.0, 20.0, 30.0)):
        for col, x in enumerate(range(-205, 206, 12)):
            if (-165 < x < -95) or (95 < x < 165) or (-42 < x < 43):
                continue
            hole = fx.rect_poly(x + (6 if row % 2 else 0), z, 5.0, 3.0, chamfer=1.2)
            rear.hole(hole)
            m.wall('cavity-wall', hole, rear.y, rear.inn(2.0), inward=True)
            m.fill('detail', [hole], rear.inn(2.0), rear.side, spec.swatch_uv('cavity'))

    for x in (-130.0, 130.0):
        m.box('jack-plastic', (x, rear.inn(1.2), 0), (64.0, 2.2, 58.0), skip=rear.back)
        for sx in (-18.0, 0.0, 18.0):
            for z in (-16.0, 0.0, 16.0):
                m.frustum('cavity-wall', 'contact-gold', x + sx, rear.out(.02), z,
                          4.5, 4.0, .22, rear.side, n=12)
    for x, sw in ((-28.0, 'pull-orange'), (-10.0, 'led-green'), (10.0, 'pull-blue'), (28.0, 'contact-gold')):
        m.box(sw, (x, rear.inn(.9), 0), (12.0, 1.7, 52.0), skip=rear.back)

    # Close the two service panels after their holes have been accumulated.
    for panel in (front, rear):
        m.fill('detail', [panel.outer] + panel.holes, panel.y, panel.side,
               spec.swatch_uv('nickel'))
        for (x0, z0), (x1, z1) in zip(panel.outer, panel.outer[1:] + panel.outer[:1]):
            dx, dz = x1 - x0, z1 - z0
            m.quad('nickel', [(x0, panel.y, z0), (x1, panel.y, z1),
                              (x1, panel.inn(panel.skirt), z1),
                              (x0, panel.inn(panel.skirt), z0)],
                   Vector((dz, 0, -dx)))

    mats = fx.make_materials('c9300', 'delta')
    objs = m.finish(mats)
    label_mat = bpy.data.materials.new('delta-dph20-label')
    label_mat.diffuse_color = (.88, .89, .90, 1)
    objs.append(_module_label('DELTA  DPH  20 kW', width, height, label_mat,
                              y_mm=-.09, z_mm=-36.0))
    objs.append(_rear_labels((
        ('3915102002-S', 0, 36.0, .00048),
        ('POWER', -130.0, -34.0, .00038), ('POWER', 130.0, -34.0, .00038),
    ), 'delta-dph20-rear-labels', y_mm=depth - .08))
    fx.export(objs, out)


def _extreme_slx9740_psu(out, label, width, height, depth, input_kind, airflow):
    """Exact-envelope Extreme SLX 9740 1600 W AC/DC hot-swap PSU.

    Extreme publishes the PSU dimensions and official installation drawings.
    Those drawings establish the service-face inlet/terminal block, intake,
    latch and U-handle family. Small offsets remain authored because the guide
    is not a dimensioned manufacturing drawing. The face is at Y=0 and the
    module inserts toward -Y into a rear chassis bay.
    """
    sku = spec.c9300()
    m = fx.Model(f'extreme-{label.lower()}', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.35, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.4, chamfer=.8)
    back = fx.Panel(m, -depth + .35, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.2, chamfer=.8)

    if input_kind == 'ac':
        fx.iec_inlet(face, -21.5, -1.5, w=22.0, h=13.5)
        fan_x = 20.0
    else:
        fx.terminal_block(face, -22.5, -1.0, 26.0, 15.0, 2, depth=8.0)
        fan_x = 20.0
    fx.fan_tray(face, fan_x, 0, 35.0, 35.0, r=13.4, blades=7)

    # Official drawings show a U-shaped extraction handle wrapping the fan,
    # plus a separate left release latch. Keep both inside the published depth.
    for x in (7.0, 33.0):
        m.box('nickel-dark', (x, -.16, 0), (3.0, .28, 27.0))
    m.box('nickel-dark', (20.0, -.16, -13.5), (29.0, .28, 3.0))
    tab_swatch = 'led-red' if airflow == 'front-to-back' else 'pull-blue'
    m.box(tab_swatch, (-40.0, -.9, -1.0), (4.5, 1.0, 22.0))
    fx.led(face, -4.0, 13.5, 'led-green', r=1.25, proud=.2)
    fx.screw(face, -4.0, -13.5, r=1.2, proud=.25)

    # Long folded cover seams and rear blind-mate contacts make the cartridge
    # read as a removable PSU at oblique views without adding exterior volume.
    for y in (-depth * .25, -depth * .55, -depth * .82):
        m.box('nickel-dark', (0, y, height / 2 - .8), (width - 5.0, 1.2, 1.2))
    for x in (-20.0, 0.0, 20.0):
        m.box('contact-gold', (x, -depth + 1.0, 0), (7.0, 1.4, 12.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'extreme'))
    objs.append(_rear_labels(((label, 0, 14.8, .00025),
                              ('AIR OUT' if airflow == 'front-to-back' else 'AIR IN', -17.0, -14.8, .00020)),
                             f'extreme-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _cisco_c9300_psu(out, label, width, height, depth, face_kind):
    """Exact-envelope Catalyst 9300 PWR-C1 hot-swap PSU family.

    Cisco publishes the per-SKU dimensions and installation illustrations.
    The illustrations establish the grille, input, indicators, latch and
    folded extraction/cord-retainer hardware; their small offsets are visual
    cues rather than manufacturing CAD. The service face is Y=0 and the PSU
    inserts toward -Y from the switch rear.
    """
    sku = spec.c9300()
    m = fx.Model(f'cisco-{label.lower()}', sku)
    m.box('psu-body', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.28, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.2, chamfer=.65)
    back = fx.Panel(m, -depth + .28, -1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.0, chamfer=.6)

    if face_kind == 'dc-715':
        _perforated_insert(face, 21.0, 1.0, 31.0, 30.0, 6, 6, 1.35)
        fx.terminal_block(face, -16.0, -3.0, 31.0, 17.0, 3, depth=7.0)
        # The official drawing shows a guarded three-pole terminal group plus
        # a separate grounding point under a removable safety cover.
        fx.screw(face, -34.0, -3.0, r=2.1, proud=.22)
        m.box('nickel-dark', (-16.0, -.10, -12.4), (34.0, .18, 3.0))
        led_x = (-32.0, -25.0)
    else:
        grille_x = -20.0 if face_kind == 'ac-1900' else -21.0
        grille_w = 35.0 if face_kind == 'ac-1900' else 33.0
        _perforated_insert(face, grille_x, 1.0, grille_w, 30.0, 7, 6, 1.35)
        fx.iec_inlet(face, 17.0, 2.0, w=25.0, h=14.5)
        # Flat cord-retainer root and release latch from Cisco's service view.
        m.box('nickel-dark', (32.8, -.12, 2.0), (5.0, .22, 19.0))
        led_x = (-34.0, -27.0)

    for x, swatch in zip(led_x, ('led-green', 'led-green')):
        fx.led(face, x, 16.2, swatch, r=1.05, proud=.18)
    # Folded extraction handle stays within Cisco's published envelope.
    for x in (-29.0, 29.0):
        m.box('nickel-dark', (x, -.12, -14.8), (3.0, .22, 7.0))
    m.box('nickel-dark', (0, -.12, -17.0), (61.0, .22, 3.0))
    m.box('drive-latch', (38.5, -.16, -8.0), (3.5, .30, 13.0))

    # Folded sheet-metal seams and the blind-mate edge connector keep the
    # long cartridge readable at oblique angles without exceeding the box.
    for y in (-depth * .22, -depth * .50, -depth * .78):
        m.box('nickel-dark', (0, y, height / 2 - .75), (width - 5.0, 1.0, 1.0))
    for x in (-22.0, -7.0, 8.0, 23.0):
        m.box('contact-gold', (x, -depth + .8, 0), (7.0, 1.1, 11.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels(((label, 0, 15.5, .00023),),
                             f'cisco-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _cisco_c9300_fan(out, label, width, height, depth):
    """Exact-envelope FAN-T2 hot-swap cartridge from Cisco's HIG drawing."""
    sku = spec.c9300()
    m = fx.Model(f'cisco-{label.lower()}', sku)
    m.box('psu-body', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.25, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.0, chamfer=1.0)
    back = fx.Panel(m, -depth + .25, -1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.0, chamfer=.8)
    _perforated_insert(face, 1.0, 2.0, 23.0, 27.0, 4, 6, 1.45)
    fx.led(face, -16.5, 15.0, 'led-green', r=1.2, proud=.18)

    # Cisco shows two pinch/extraction loops flanking the exhaust grille.
    for x in (-15.5, 16.5):
        m.box('nickel-dark', (x, -.12, -2.5), (3.0, .22, 24.0))
    for z in (-14.5, 9.5):
        m.box('nickel-dark', (0.5, -.12, z), (35.0, .22, 3.0))
    m.box('drive-latch', (20.0, -.16, -1.5), (2.8, .30, 12.0))
    for y in (-depth * .30, -depth * .62):
        m.box('nickel-dark', (0, y, height / 2 - .75), (width - 3.5, 1.0, 1.0))
        m.box('nickel-dark', (0, y, -height / 2 + .75), (width - 3.5, 1.0, 1.0))
    for x in (-7.0, 0.0, 7.0):
        m.box('contact-gold', (x, -depth + .8, 0), (3.8, 1.1, 9.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels(((label, 0, -17.0, .00024),),
                             f'cisco-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _mikrotik_up1302c12(out, width, height, depth):
    """Exact-envelope MikroTik UP1302C-12 internal open-frame PSU.

    MikroTik publishes a 55 x 106 x 34 mm envelope and an official isolated
    product photograph.  The photo establishes the exposed green PCB, two
    yellow-wrapped transformers, copper inductors, capacitors, heat sinks and
    four mounting points.  Component locations are authored visual cues; the
    board and overall assembled envelope stay exact.  Unlike rear hot-swap
    cartridges, this service part is mounted horizontally inside the host.
    """
    sku = spec.c9300()
    m = fx.Model('mikrotik-up1302c12', sku)
    board_z = -height / 2 + .8
    m.box('pcb-green', (0, 0, board_z), (width, depth, 1.6))

    # Dark mounting pads make the four through-holes legible without cutting
    # the lightweight board mesh.  All cues remain within the 55 x 106 board.
    for x in (-22.5, 22.5):
        for y in (-47.5, 47.5):
            m.box('cavity', (x, y, board_z + .86), (5.0, 5.0, .12))
            m.box('screw', (x, y, board_z + 1.0), (1.4, 1.4, .25))

    # Major official-photo silhouettes.  The larger transformer reaches the
    # published 34 mm height; the other packages stay below that limit.
    m.box('led-amber', (12.5, 22.0, .8), (24.0, 29.0, 32.4))
    m.box('led-amber', (10.5, -18.0, -2.0), (20.0, 20.0, 26.8))
    m.box('nickel-dark', (-20.5, 23.0, -1.5), (4.0, 42.0, 27.0))
    m.box('nickel-dark', (23.0, 33.0, -1.8), (4.0, 29.0, 26.4))
    for x in (-23.5, -20.5, -17.5):
        m.box('nickel', (x, 22.0, 1.0), (1.2, 39.0, 25.0))
    for x in (20.5, 23.0, 25.0):
        m.box('nickel', (x, 34.0, .4), (1.0, 26.0, 23.0))

    # Cylindrical electrolytics stand upright from the board.  This helper
    # emits prisms along Z because the shared face helper extrudes along Y.
    def z_cylinder(x, y, radius, component_h, sw_side='jack-plastic', sw_top='nickel-dark', sides=16):
        z0 = board_z + .8
        z1 = min(height / 2, z0 + component_h)
        ring0 = [(x + radius * math.cos(2 * math.pi * i / sides),
                  y + radius * math.sin(2 * math.pi * i / sides), z0) for i in range(sides)]
        ring1 = [(a, b, z1) for a, b, _ in ring0]
        for i in range(sides):
            a0, a1 = ring0[i], ring0[(i + 1) % sides]
            b0, b1 = ring1[i], ring1[(i + 1) % sides]
            nx, ny = (a0[0] + a1[0]) / 2 - x, (a0[1] + a1[1]) / 2 - y
            m.quad(sw_side, [a0, a1, b1, b0], Vector((nx, ny, 0)))
        m.face('detail', ring1, spec.swatch_uv(sw_top), Vector((0, 0, 1)))

    z_cylinder(-10.0, 36.0, 7.0, 29.0)
    z_cylinder(-17.0, -21.0, 5.0, 17.0)
    z_cylinder(21.0, -34.0, 4.0, 13.0)
    z_cylinder(14.5, -40.0, 3.4, 10.0)

    # Rectifier, fuse, output header and small passives visible in the product
    # photograph.  Their identities and exact coordinates are not asserted.
    m.box('usb-white', (-18.5, -45.0, -10.2), (10.0, 8.0, 10.4))
    m.box('jack-plastic', (-7.5, -42.0, -10.4), (8.0, 10.0, 9.8))
    m.box('led-amber', (5.0, -37.0, -10.6), (8.5, 14.0, 9.4))
    m.box('usb-white', (22.0, 47.0, -9.0), (9.0, 8.0, 12.5))
    for x, y in ((-3, 4), (-16, -3), (2, -43), (15, 46), (-21, 46)):
        m.box('jack-plastic', (x, y, -11.4), (5.0, 7.0, 6.0))

    mats = fx.make_materials('c9300', 'mikrotik')
    objs = m.finish(mats)
    copper_mat = bpy.data.materials.new('up1302c12-copper')
    copper_mat.diffuse_color = (.72, .28, .07, 1)
    copper_mat.use_nodes = True
    copper_bsdf = copper_mat.node_tree.nodes['Principled BSDF']
    copper_bsdf.inputs['Base Color'].default_value = (.72, .28, .07, 1)
    copper_bsdf.inputs['Metallic'].default_value = .62
    copper_bsdf.inputs['Roughness'].default_value = .28

    # Three toroidal inductors are the strongest product-photo cue.  They use
    # the shared metallic contact material and modest segments to keep the GLB
    # light while retaining rounded copper windings.
    for name, x, y, major, minor, z in (
        ('input-inductor', -16.0, -4.0, 5.3, 1.5, -7.2),
        ('pfc-inductor', 2.0, -18.0, 6.5, 1.7, -6.7),
        ('filter-inductor', -14.0, -35.0, 3.9, 1.15, -9.0),
    ):
        bpy.ops.mesh.primitive_torus_add(major_radius=major * .001, minor_radius=minor * .001,
                                         major_segments=28, minor_segments=8,
                                         location=(x * .001, y * .001, z * .001))
        torus = bpy.context.object
        torus.name = f'up1302c12-{name}'
        torus.data.materials.append(copper_mat)
        objs.append(torus)

    label_mat = bpy.data.materials.new('up1302c12-label')
    label_mat.diffuse_color = (.10, .12, .10, 1)
    bpy.ops.object.text_add(location=(12.5e-3, 22.0e-3, 16.96e-3))
    label = bpy.context.object
    label.name = 'up1302c12-label'
    label.data.body = 'UP1302C-12'
    label.data.align_x = 'CENTER'
    label.data.align_y = 'CENTER'
    label.scale = (.0016, .0016, .0016)
    bpy.ops.object.convert(target='MESH')
    label.data.materials.append(label_mat)
    objs.append(label)
    fx.export(objs, out)


def _ale_os6560_bppx(out, width, height, depth):
    """Exact-envelope ALE OS6560-BP-PX 920 W hot-swap AC PSU.

    ALE publishes the 40 x 73 x 185 mm (H x W x L) envelope. Its current
    hardware guide identifies this cartridge as PS-920W-AC-P / YPEB0920AM
    and labels the service-face air vent, status LEDs, lock tab and AC inlet.
    Their offsets are authored from the guide's non-dimensioned line drawing;
    no vendor artwork or manufacturing CAD is embedded. The service face is
    Y=0 and the body inserts toward -Y from the switch rear.
    """
    sku = spec.c9300()
    m = fx.Model('ale-os6560-bppx', sku)
    m.box('psu-body', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.28, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.2, chamfer=.7)
    back = fx.Panel(m, -depth + .28, -1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.0, chamfer=.6)

    # The large left field is the fan/air vent in ALE's service drawing.
    # Rear-bay service faces are viewed from +Y, which mirrors local X in the
    # product-shot camera; positive local X therefore renders on the viewer's
    # left, matching ALE's drawing.
    _perforated_insert(face, 16.0, 0, 34.0, 32.0, 7, 6, 1.25)
    # Lower-right IEC inlet, two upper-right status LEDs and the far-right
    # spring lock reproduce the documented service-face inventory.
    fx.iec_inlet(face, -17.0, -6.0, w=21.0, h=13.0)
    fx.led(face, -10.5, 13.2, 'led-green', r=1.05, proud=.18)
    fx.led(face, -17.0, 13.2, 'led-green', r=1.05, proud=.18)
    m.box('drive-latch', (-34.0, -.16, 0), (3.2, .30, 20.0))
    m.box('nickel-dark', (-30.8, -.12, -6.0), (2.6, .22, 16.0))

    # Folded cover seams and blind-mate contacts make the long cartridge
    # legible at oblique angles while remaining inside the exact envelope.
    for y in (-depth * .25, -depth * .52, -depth * .79):
        m.box('nickel-dark', (0, y, height / 2 - .75), (width - 4.0, 1.0, 1.0))
    for x in (-22.0, -8.0, 7.0, 22.0):
        m.box('contact-gold', (x, -depth + .8, 0), (7.0, 1.1, 11.0), skip='-y')
    face.build()
    back.build()

    # The guide names the indicators in the callout text but does not show a
    # dimensioned face legend. Avoid inventing a printed label or extending
    # the authored service-face inventory beyond the published metal envelope.
    fx.export(m.finish(fx.make_materials('c9300', 'ale')), out)


def _juniper_ex4400_1600w_psu(out, width, height, depth):
    """Exact-envelope JPSU-1600-C-AC-AFO hot-swap PSU for EX4400.

    Juniper publishes the shared EX4400 PSU envelope as 83 x 40.4 x
    225.6 mm. Figure 3 / Figure 11 in the power-system topic show the fan,
    orange AIR OUT pull handle, IEC inlet, ejector lever and OUT.OK LED.
    Their offsets are proportional cues from the official non-dimensioned
    line drawing; the service face is Y=0 and the body inserts toward -Y.
    """
    sku = spec.c9300()
    m = fx.Model('juniper-ex4400-1600w', sku)
    m.box('psu-body', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.28, 1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.2, chamfer=.7)
    back = fx.Panel(m, -depth + .28, -1, spec.swatch_uv('psu-body'), width, height,
                    skirt=1.0, chamfer=.6)

    # The official rear view shows a large fan on viewer-left. A +Y service
    # face is mirrored by the product-shot camera, so positive local X lands
    # on viewer-left, matching the source illustration.
    fx.fan_tray(face, 21.5, 0, 35.0, 35.0, r=14.1, blades=7)
    fx.iec_inlet(face, -14.5, -1.0, w=21.0, h=15.0)
    fx.led(face, -1.5, 11.8, 'led-green', r=1.25, proud=.22)

    # The orange front-to-back airflow handle lies across the fan field. It
    # stays inside the published envelope while retaining the real U-profile.
    m.box('pull-orange', (21.5, -.75, -7.0), (35.0, .9, 4.4))
    m.box('pull-orange', (37.0, -.72, -1.0), (4.0, .85, 16.0))
    m.box('pull-orange', (6.0, -.72, -1.0), (4.0, .85, 16.0))

    # Juniper calls out the broad, ribbed ejector lever beside the inlet.
    # A dark paddle with a recessed centre reads like the official hinged
    # latch instead of a generic vertical trim strip.
    m.box('rubber', (-35.5, -.62, -1.0), (10.5, .75, 24.0))
    m.box('nickel-dark', (-35.5, -1.04, -1.0), (6.5, .12, 15.0))
    for z in (-5.0, -1.0, 3.0):
        m.box('nickel', (-35.5, -1.12, z), (4.2, .10, .9))
    # Fasteners belong to the raised fan housing, not to the faceplate cutout;
    # using a separate plane avoids overlapping face holes during triangulation.
    screw_plane = fx.Plane(m, face.inn(.85), face.side)
    for x in (5.0, 38.0):
        for z in (-16.0, 16.0):
            fx.screw(screw_plane, x, z, r=1.15)

    # Folded cover seams and blind-mate contacts keep the long cartridge
    # readable in three-quarter views without exceeding the exact envelope.
    m.box('nickel-dark', (0, -depth * .62, height / 2 - .22),
          (width - 15.0, depth * .48, .32))
    for y in (-depth * .30, -depth * .56, -depth * .82):
        m.box('nickel-dark', (width / 2 - .18, y, 0), (.28, 18.0, 15.0))
    for y in (-depth * .27, -depth * .53, -depth * .79):
        m.box('nickel-dark', (0, y, height / 2 - .8), (width - 4.0, 1.0, 1.0))
    for x in (-23.0, -8.0, 8.0, 23.0):
        m.box('contact-gold', (x, -depth + .8, 0), (7.0, 1.1, 11.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'juniper'))
    objs.append(_rear_labels((('OUT.OK', -1.5, 16.0, .00016), ('AIR OUT', 21.5, -14.0, .00015)),
                             'juniper-ex4400-1600w-labels', y_mm=-.02))
    fx.export(objs, out)


def _juniper_ex4400_em(out, label, port_kind, width, height, depth):
    """Dedicated EX4400 extension-module visual from Juniper's line figures.

    Juniper verifies the exact 1C/4S/4Y identities, port inventory, weights,
    hot-service sequence and installed host depth, but not a standalone module
    envelope.  The 74 x 32 x 55 mm box is therefore an explicitly authored
    fit inside NetGeo's 76 x 34 mm EX4400 bay, never a vendor dimension.
    """
    sku = spec.c9300()
    prefix = label.lower()
    m = fx.Model(prefix, sku)
    # Front-inserted FRU: the exterior service face is at Y=0 and the body
    # extends into the switch along +Y, matching the shared module-anchor rule.
    m.box('psu-body', (0, depth / 2, 0), (width, depth, height), skip='-y')
    face = fx.Panel(m, -.1, -1, spec.swatch_uv('psu-body'), width, height,
                    skirt=2.0, chamfer=1.2)

    # Both official views show broad captive screws at the face extremes.
    for x in (-width / 2 + 5.2, width / 2 - 5.2):
        fx.screw(face, x, 0, r=2.35, proud=.45)

    if port_kind == 'qsfp':
        fx.qsfp_cage(face, -8.0, -3.5)
        for x in (-15.5, -10.5, -5.5, -.5):
            fx.led(face, x, 7.2, 'led-off', r=.72, proud=.22)
        top_vents = (-23, -16, -9, -2, 5, 12, 19, 26)
        bottom_vents = (-22, -14, -6, 2, 10, 18)
    else:
        port_x = (-22.0, -7.4, 7.4, 22.0)
        for x in port_x:
            fx.sfp_cage(face, x, -4.0)
            fx.led(face, x - 2.5, 7.1, 'led-off', r=.66, proud=.20)
            fx.led(face, x + 2.5, 7.1, 'led-off', r=.66, proud=.20)
        if label.endswith('4Y'):
            # Figure 3 shifts the upper/lower perforation cadence relative to
            # Figure 2; retain that small real visual discriminator even
            # though both versions use the same SFP-family cage outline.
            top_vents = (-22, -14, -6, 2, 10, 18, 26)
            bottom_vents = (-23, -16, -9, -2, 5, 12, 19, 26)
        else:
            top_vents = (-23, -16, -9, -2, 5, 12, 19, 26)
            bottom_vents = (-22, -15, -8, -1, 6, 13, 20)

    # Six-sided apertures retain the two ventilation bands visible in the
    # official figures.  Dark backing avoids seeing through the cartridge.
    for x in top_vents:
        face.hole(fx.circle_poly(x, 12.1, 1.55, 6))
    for x in bottom_vents:
        face.hole(fx.circle_poly(x, -13.0, 1.55, 6))
    m.box('cavity', (1.5, 2.4, 12.1), (55.0, .8, 4.5), skip='+y -y')
    m.box('cavity', (-1.0, 2.4, -13.0), (50.0, .8, 4.5), skip='+y -y')

    # Folded guide rails and blind-mate contacts communicate a removable FRU
    # in oblique views while staying inside the authored service envelope.
    for x in (-width / 2 + 2.0, width / 2 - 2.0):
        m.box('nickel-dark', (x, depth * .52, 0), (1.0, depth - 7.0, height - 5.0))
    for x in (-18.0, -9.0, 0, 9.0, 18.0):
        m.box('contact-gold', (x, depth - .7, 0), (5.0, 1.2, 7.5), skip='+y')
    face.build()
    fx.export(m.finish(fx.make_materials('c9300', 'juniper')), out)


def _raisecom_rpd2151(out, width, height, depth):
    """Exact-envelope Raisecom RPD2151-48S48 hot-swap -48 VDC card.

    Raisecom publishes the 97 x 25 x 222 mm W x H x D envelope and a front
    service drawing with two captive fasteners, PWR/ALM indicators and a
    three-pole BGND/-48V/RTN terminal.  The drawing is not dimensioned, so
    component offsets are restrained authored cues inside the exact box.
    """
    sku = spec.c9300()
    m = fx.Model('raisecom-rpd2151', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.32, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.0, chamfer=.55)
    back = fx.Panel(m, -depth + .32, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=.8, chamfer=.45)

    # Figure 3-11: large captive fasteners at both ends, two indicators, and
    # one blue guarded three-pole DC terminal. All geometry stays within the
    # published module envelope; no vendor artwork is embedded.
    for x in (-41.0, 41.0):
        fx.screw(face, x, 0, r=4.8, proud=.16)
    fx.led(face, -20.0, 0, 'led-green', r=1.8, proud=.16)
    fx.led(face, -12.0, 0, 'led-red', r=1.8, proud=.16)
    m.box('pull-blue', (19.0, -.48, 0), (31.0, .52, 13.0))
    terminal_plane = fx.Plane(m, -.78, 1)
    for x in (11.0, 19.0, 27.0):
        fx.screw(terminal_plane, x, 0, r=2.05, proud=.08)

    # Folded card rails and blind-mate contacts make insertion depth legible
    # in three-quarter views without claiming internal electrical layout.
    for y in (-depth * .28, -depth * .56, -depth * .82):
        m.box('nickel-dark', (0, y, height / 2 - .55), (width - 8.0, 1.0, .8))
    for x in (-24.0, -8.0, 8.0, 24.0):
        m.box('contact-gold', (x, -depth + .8, 0), (7.0, 1.0, 8.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'raisecom'))
    objs.append(_rear_labels((('RPD2151', -28.0, 7.0, .00016),
                              ('PWR  ALM', -16.0, -7.0, .00012),
                              ('BGND  -48V  RTN', 19.0, 8.0, .00010)),
                             'raisecom-rpd2151-labels', y_mm=-.02))
    fx.export(objs, out)


def _raisecom_fans381(out, width, height, depth):
    """Exact-envelope Raisecom ISCOM6860-10-FANS381 hot-swap fan tray.

    Raisecom publishes 36.8 x 264.3 x 216 mm W x H x D, six embedded fans,
    PWR/ALM indicators, a pull handle and one captive front fastener.  Only
    the front inventory is shown; the six rear fan centres are therefore
    evenly authored inside the exact tray while preserving the verified count.
    """
    sku = spec.c9300()
    m = fx.Model('raisecom-fans381', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.34, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.0, chamfer=.55)
    back = fx.Panel(m, -depth + .62, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=.8, chamfer=.45)

    fx.led(face, 0, 72.0, 'led-red', r=1.8, proud=.14)
    fx.led(face, 0, 58.0, 'led-green', r=1.8, proud=.14)
    # Figure 2-1 shows a broad U-shaped extraction handle and a large captive
    # fastener. The handle is folded within the published total depth.
    for x in (-8.5, 8.5):
        m.box('nickel-dark', (x, -.48, 4.0), (3.0, .52, 34.0))
    m.box('nickel-dark', (0, -.48, -12.0), (20.0, .52, 3.0))
    fx.screw(face, 0, -103.0, r=4.5, proud=.15)

    # Six embedded fans are vendor-verified. Their exact internal centres are
    # unpublished; an even one-column stack is a transparent authored cue.
    for z in (-96.0, -57.6, -19.2, 19.2, 57.6, 96.0):
        fx.fan_tray(back, 0, z, 33.0, 33.0, r=12.8, blades=7)
    for y in (-depth * .30, -depth * .58, -depth * .84):
        m.box('nickel-dark', (width / 2 - .45, y, 0), (.7, 1.2, height - 8.0))
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'raisecom'))
    objs.append(_rear_labels((('FANS381', 0, 116.0, .00014),
                              ('ALM', 0, 79.0, .00010),
                              ('PWR', 0, 45.0, .00010)),
                             'raisecom-fans381-labels', y_mm=-.02))
    fx.export(objs, out)


def _zte_9900_psu(out, label, width, height, depth, input_kind):
    """Exact-envelope ZXR10 9900 hot-plug power module.

    ZTE's Product Introduction V1.02.10 publishes the three-axis module
    envelopes and power-system class.  It does not publish a dimensioned
    service-face drawing, so the connector, grille, latch and indicator
    positions below are restrained authored cues rather than CAD claims.
    The service face is Y=0 and the module inserts toward -Y.
    """
    sku = spec.c9300()
    m = fx.Model(f'zte-{label.lower()}', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.28, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.2, chamfer=.7)
    back = fx.Panel(m, -depth + .28, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.0, chamfer=.6)

    if input_kind == 'ac':
        _perforated_insert(face, -25.0, 0, 39.0, 31.0, 8, 6, 1.25)
        fx.iec_inlet(face, 22.0, -1.0, w=24.0, h=15.0)
        fx.led(face, 40.0, 12.5, 'led-green', r=1.15, proud=.18)
        fx.led(face, 40.0, 7.5, 'led-red', r=1.15, proud=.18)
        # A flat U-shaped extraction handle remains inside the verified face.
        for x in (34.0, 45.0):
            m.box('nickel-dark', (x, -.12, -9.5), (2.4, .22, 17.0))
        m.box('nickel-dark', (39.5, -.12, -17.0), (13.4, .22, 2.5))
    else:
        # The wide DC panel has enough room for a guarded high-current input,
        # status lamps and extraction handle. Their offsets are authored.
        _perforated_insert(face, -63.0, 0, 49.0, 31.0, 9, 6, 1.3)
        fx.terminal_block(face, -14.0, -1.0, 47.0, 18.0, 2, depth=7.0)
        for x, swatch in ((18.0, 'led-green'), (25.0, 'led-red')):
            fx.led(face, x, 12.5, swatch, r=1.2, proud=.18)
        for x in (49.0, 80.0):
            m.box('nickel-dark', (x, -.12, -1.0), (3.0, .22, 28.0))
        for z in (-15.0, 13.0):
            m.box('nickel-dark', (64.5, -.12, z), (34.0, .22, 3.0))

    # Folded cover seams and blind-mate contacts make the exact long/short
    # envelopes legible at oblique angles without adding exterior volume.
    for y in (-depth * .28, -depth * .57, -depth * .84):
        m.box('nickel-dark', (0, y, height / 2 - .75), (width - 5.0, 1.0, 1.0))
    contact_span = min(width * .32, 42.0)
    for x in (-contact_span, 0.0, contact_span):
        m.box('contact-gold', (x, -depth + .8, 0), (7.0, 1.1, 11.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'zte'))
    objs.append(_rear_labels(((label, 0, 16.0, .00020),),
                             f'zte-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _zte_9900_fan(out, label, width, height, depth):
    """Exact 84.4 x 84.4 x 233.6 mm ZXR10 9900 fan cartridge."""
    sku = spec.c9300()
    m = fx.Model(f'zte-{label.lower()}', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.3, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.2, chamfer=1.0)
    back = fx.Panel(m, -depth + .3, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.0, chamfer=.8)
    fx.fan_tray(face, -5.0, 1.0, 66.0, 66.0, r=27.0, blades=9)
    fx.led(face, 34.0, 30.0, 'led-green', r=1.5, proud=.2)
    fx.screw(face, 34.0, -30.0, r=1.5, proud=.2)
    # Narrow pinch handle on the right edge; the source does not dimension it.
    for z in (-21.0, 20.0):
        m.box('nickel-dark', (34.0, -.12, z), (3.0, .22, 15.0))
    m.box('nickel-dark', (34.0, -.12, -.5), (3.0, .22, 31.0))
    for y in (-depth * .32, -depth * .66):
        m.box('nickel-dark', (0, y, height / 2 - .8), (width - 4.0, 1.2, 1.2))
        m.box('nickel-dark', (0, y, -height / 2 + .8), (width - 4.0, 1.2, 1.2))
    for x in (-8.0, 0.0, 8.0):
        m.box('contact-gold', (x, -depth + .8, 0), (4.0, 1.1, 10.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'zte'))
    objs.append(_rear_labels(((label, 0, -36.0, .00020),),
                             f'zte-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _ocp_nic_sff(out, label, width, height, depth, jacks):
    """OCP NIC 3.0 SFF card at its standard keep-in envelope (76 x 115 mm, 13.50 mm thick).

    OCP NIC 3.0 Design Specification Rev 1.00 s2.1 gives the SFF footprint (76 x 115 mm) and s2.5.1 Fig. 27 the
    11.50 mm restricted component height above the PCB plus the 2.00 mm bottom-side keep-in: 13.50 mm in total.
    This is the form-factor maximum, not a measured card. The jack pitch, status lamps and edge-connector cue are
    authored; the service face is Y=0 and the card inserts toward -Y.
    """
    m = fx.Model(f'ocp-{label.lower()}', spec.c9300())
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.28, 1, spec.swatch_uv('nickel'), width, height, skirt=1.0, chamfer=.5)
    back = fx.Panel(m, -depth + .28, -1, spec.swatch_uv('nickel'), width, height, skirt=1.0, chamfer=.5)
    pitch = 17.0
    for i in range(jacks):
        fx.rj45(face, (i - (jacks - 1) / 2) * pitch, -1.0, leds=('led-off', 'led-off'))
    for y in (-depth * .3, -depth * .62):
        m.box('nickel-dark', (0, y, height / 2 - .6), (width - 4.0, 1.0, 1.0))
    m.box('contact-gold', (0, -depth + .8, 0), (width * .6, 1.1, 5.0), skip='-y')
    face.build()
    back.build()
    objs = m.finish(fx.make_materials('c9300', 'cisco'))
    objs.append(_rear_labels(((label, 0, -5.4, .00016),), f'ocp-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


def _extreme_slx9740_fan(out, label, width, height, depth, airflow):
    """Exact-envelope XN-FAN-003 hot-swap fan cartridge for SLX 9740-40C."""
    sku = spec.c9300()
    m = fx.Model(f'extreme-{label.lower()}', sku)
    m.box('nickel', (0, -depth / 2, 0), (width, depth, height), skip='-y +y')
    face = fx.Panel(m, -.35, 1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.2, chamfer=.7)
    back = fx.Panel(m, -depth + .35, -1, spec.swatch_uv('nickel'), width, height,
                    skirt=1.0, chamfer=.7)
    fx.fan_tray(face, 0, 1.0, 36.0, 36.0, r=13.7, blades=7)

    # The guide illustration shows the spring-clip pull tab below the fan.
    # Extreme identifies F airflow with red and R airflow with blue.
    tab_swatch = 'led-red' if airflow == 'front-to-back' else 'pull-blue'
    m.box(tab_swatch, (0, -.9, -16.8), (23.0, 1.0, 4.5))
    fx.led(face, 14.8, 15.0, 'led-green', r=.9, proud=.2)
    for y in (-depth * .26, -depth * .52, -depth * .78):
        m.box('nickel-dark', (0, y, height / 2 - 1.0), (width - 3.0, 1.4, 1.4))
        m.box('nickel-dark', (0, y, -height / 2 + 1.0), (width - 3.0, 1.4, 1.4))
    for x in (-8.0, 0.0, 8.0):
        m.box('contact-gold', (x, -depth + .9, 0), (4.0, 1.2, 10.0), skip='-y')
    face.build()
    back.build()

    objs = m.finish(fx.make_materials('c9300', 'extreme'))
    objs.append(_rear_labels(((label.removeprefix('XN-FAN-'), 0, -15.5, .00020),),
                             f'extreme-{label.lower()}-labels', y_mm=-.02))
    fx.export(objs, out)


MODULE_BUILDERS.update({
    'pwr-c1-715wac-p': ('cisco-c9300-psu', {'label': 'PWR-C1-715WAC-P', 'width': 82.55, 'height': 40.1,
                                             'depth': 309.9, 'face_kind': 'ac-standard'}),
    'pwr-c1-715wac': ('cisco-c9300-psu', {'label': 'PWR-C1-715WAC', 'width': 82.55, 'height': 40.1,
                                           'depth': 309.9, 'face_kind': 'ac-standard'}),
    'pwr-c1-1100wac-p': ('cisco-c9300-psu', {'label': 'PWR-C1-1100WAC-P', 'width': 82.55, 'height': 40.1,
                                              'depth': 348.2, 'face_kind': 'ac-standard'}),
    'pwr-c1-1900wac-p': ('cisco-c9300-psu', {'label': 'PWR-C1-1900WAC-P', 'width': 82.55, 'height': 40.1,
                                              'depth': 348.2, 'face_kind': 'ac-1900'}),
    'pwr-c1-715wdc': ('cisco-c9300-psu', {'label': 'PWR-C1-715WDC', 'width': 82.55, 'height': 40.1,
                                          'depth': 309.9, 'face_kind': 'dc-715'}),
    'fan-t2': ('cisco-c9300-fan', {'label': 'FAN-T2', 'width': 43.9, 'height': 41.1, 'depth': 107.6}),
    'up1302c-12': ('mikrotik-up1302c12', {'width': 55, 'height': 34, 'depth': 106}),
    'os6560-bp-px': ('ale-os6560-bppx', {'width': 73, 'height': 40, 'depth': 185}),
    'jpsu-1600-c-ac-afo': ('juniper-ex4400-1600w', {'width': 83, 'height': 40.4, 'depth': 225.6}),
    'rpd2151-48s48': ('raisecom-rpd2151', {'width': 97, 'height': 25, 'depth': 222}),
    'iscom6860-10-fans381': ('raisecom-fans381', {'width': 36.8, 'height': 264.3, 'depth': 216}),
    '9900acpwa': ('zte-9900-psu', {'label': '9900ACPWA', 'width': 102, 'height': 42,
                                   'depth': 450.9, 'input_kind': 'ac'}),
    '9900dcpwa': ('zte-9900-psu', {'label': '9900DCPWA', 'width': 191.3, 'height': 42,
                                   'depth': 174.7, 'input_kind': 'dc'}),
    '4xc7a08235': ('ocp-nic-sff', {'label': '4XC7A08235', 'width': 76, 'height': 13.5, 'depth': 115, 'jacks': 4}),
    '9900fanb': ('zte-9900-fan', {'label': '9900FANB', 'width': 84.4, 'height': 84.4,
                                  'depth': 233.6}),
    'gxt5-ebc72vrt2u': ('ebm', {'label': 'GXT5-EBC72VRT2U', 'width': 430, 'height': 85, 'depth': 540}),
    'srt192rmbp': ('ebm', {'label': 'SRT192RMBP', 'width': 432, 'height': 130, 'depth': 682.7}),
    'bp72v60art2u': ('bp72', {'label': 'BP72V60ART2U', 'width': 433, 'height': 88, 'depth': 600}),
    'bpe72v60art2u': ('bpe72', {'label': 'BPE72V60ART2U', 'width': 433, 'height': 88, 'depth': 600,
                                'fixed_dc_cable': True}),
    'r48-3500e': ('rect', {'label': 'R48-3500e', 'width': 85.3, 'height': 132, 'depth': 287}),
    'r48-3000e3b': ('vertiv-esure', {'label': 'R48-3000E3B', 'width': 84.5, 'height': 41, 'depth': 330,
                                     'label_swatch': 'led-green'}),
    'r48-3500e3': ('vertiv-esure', {'label': 'R48-3500e3', 'width': 84.5, 'height': 41, 'depth': 330,
                                    'label_swatch': 'led-green'}),
    'r48-3500e4': ('vertiv-esure', {'label': 'R48-3500E4', 'width': 84.5, 'height': 41, 'depth': 330,
                                    'label_swatch': 'led-green', 'light_legend': True}),
    'i230-1200': ('vertiv-esure', {'label': 'I230-1200', 'width': 84.5, 'height': 41, 'depth': 252.5,
                                   'label_swatch': 'rubber'}),
    '9pxebm72rt': ('eaton9pxebm', {'label': '9PXEBM72RT', 'width': 439.42, 'height': 86.36, 'depth': 604.52}),
    '9pxebm72rt2u': ('eaton9pxebm', {'label': '9PXEBM72RT2U', 'width': 440, 'height': 86.5, 'depth': 605}),
    'dpr-2900b-48': ('dpr2900b', {'label': 'DPR 2900B', 'width': 125.5, 'height': 41, 'depth': 269.9}),
    'network-m3': ('networkm3', {'width': 66, 'height': 41, 'depth': 132}),
    'rmcard205': ('rmcard205', {'width': 54, 'height': 36.1, 'depth': 76.5}),
    'ap9641': ('ap9641', {'width': 121, 'height': 38, 'depth': 114}),
    'rdu120': ('rdu120', {'width': 75.5, 'height': 37, 'depth': 132}),
    '02312tmx': ('huawei-pm30k', {'width': 442, 'height': 86, 'depth': 620}),
    '3915102002-s': ('delta-dph20', {'width': 445, 'height': 88, 'depth': 576}),
    'xn-acpwr-1600w-f': ('extreme-slx-psu', {'label': 'XN-ACPWR-1600W-F', 'width': 86.3, 'height': 40.1, 'depth': 240,
                                             'input_kind': 'ac', 'airflow': 'front-to-back'}),
    'xn-acpwr-1600w-r': ('extreme-slx-psu', {'label': 'XN-ACPWR-1600W-R', 'width': 86.3, 'height': 40.1, 'depth': 240,
                                             'input_kind': 'ac', 'airflow': 'back-to-front'}),
    'xn-dcpwr-1600w-f': ('extreme-slx-psu', {'label': 'XN-DCPWR-1600W-F', 'width': 86.3, 'height': 40.1, 'depth': 255,
                                             'input_kind': 'dc', 'airflow': 'front-to-back'}),
    'xn-fan-003-f': ('extreme-slx-fan', {'label': 'XN-FAN-003-F', 'width': 40.1, 'height': 40.1, 'depth': 139.9,
                                         'airflow': 'front-to-back'}),
    'xn-fan-003-r': ('extreme-slx-fan', {'label': 'XN-FAN-003-R', 'width': 40.1, 'height': 40.1, 'depth': 139.9,
                                         'airflow': 'back-to-front'}),
})
def _xcvr_module(out, family, iface):
    """Pluggable transceiver / DAC / AOC outline per its MSA. Origin = cage positive stop (the bezel plane), -Y is the
    exposed front, +Y runs into the cage. Dimensions are the standard's own; the interface cues are UNVERIFIED.

    sfp  SFF-8432 Rev 5.2a Table 4-3: E module width 13.55, S module height 8.55, T positive stop to rear 47.50,
         A length outside the cage 10.00 (recommended maximum). SFP, SFP+ and SFP28 share this outline.
    qsfp SFF-8661 Rev 2.5 Fig 5-1: width 18.35 REF, height 13.5 REF, 20 MAX outside the cage, 52.4 REF behind the
         hard stop. QSFP+, QSFP28 and QSFP-DD-compatible 4x modules share it.
    """
    w, h, front, rear = {'sfp': (13.55, 8.55, 10.0, 47.5), 'qsfp': (18.35, 13.5, 20.0, 52.4)}[family]
    m = fx.Model(f'xcvr-{family}-{iface}', spec.c9300())
    if iface == 'dac':  # cable head: metal shell behind the stop, rubber overmould over the exposed length
        m.box('transceiver', (0, rear / 2, 0), (w, rear, h))
        m.box('rubber', (0, -front / 2, 0), (w, front, h), skip='+y')
    else:
        cue = .2  # cues stand this far proud of the face so the exported length is exactly front + rear
        m.box('transceiver', (0, (rear - front + cue) / 2, 0), (w, front + rear - cue, h))
        y0 = -front + cue / 2
        for sx in ((-1, 1) if iface == 'lc' else (0,)):
            m.box('bore', (sx * w * .23, y0, h * .08), (w * (.26 if iface == 'lc' else .62), cue, h * (.36 if iface == 'lc' else .30)))
        m.box('pull-blue', (0, y0, -h * .34), (w * .6, cue, h * .16))
    fx.export(m.finish(fx.make_materials('c9300', 'cisco')), out)


def _mikrotik_splusrj10(out):
    """Exact S+RJ10 SKU on its normative SFF-8432 body.

    SFF-8432 Rev 5.2a verifies the 13.55 x 8.55 mm body and 47.50 mm
    positive-stop-to-rear length. MikroTik publishes clear exact-product
    photography but no dimensioned copper nose drawing, so nose dimensions,
    latch offsets and the small pull cue are authored visual proportions.
    """
    body_w, body_h, rear = 13.55, 8.55, 47.5
    nose_w, nose_h, nose_l = 15.5, 13.2, 18.0
    m = fx.Model('mikrotik-splusrj10', spec.c9300())

    # Normative cage body. Its front face is omitted where the wider copper
    # nose joins it; the rear remains closed around the card-edge cue.
    m.box('transceiver', (0, rear / 2, 0), (body_w, rear, body_h), skip='-y')
    m.box('contact-gold', (0, rear - .8, -1.35), (10.4, 1.6, .72), skip='+y -y')

    # Official-photo-guided RJ45 service nose. Leave both end faces open so
    # the real front opening and the body join do not create coplanar shards.
    m.box('nickel', (0, -nose_l / 2, 0), (nose_w, nose_l, nose_h), skip='+y -y')
    front = fx.Panel(m, -nose_l, -1, lambda x, y, z: spec.swatch_uv('nickel'),
                     nose_w, nose_h, skirt=2.0, chamfer=.45)
    fx.rj45(front, 0, .15, w=11.9, h=9.1, surround='nickel-dark', contacts=True)
    front.build()

    # The product photograph shows a white identification patch, twin top
    # retention tabs and a small bottom pull/release cue. No vendor artwork is
    # embedded; these shapes only reproduce the physical reading hierarchy.
    m.box('psu-label', (0, 27.0, body_h / 2 + .08), (11.2, 25.5, .16), skip='-z')
    for x in (-3.25, 3.25):
        m.box('cage-spring', (x, 5.2, body_h / 2 + .42), (2.5, 6.6, .84), skip='-z')
    m.box('nickel-dark', (0, -15.0, -nose_h / 2 - .55), (7.6, 4.4, 1.1), skip='+z')

    fx.export(m.finish(fx.make_materials('c9300', 'cisco')), out)


MODULE_BUILDERS.update({
    'xcvr-sfp-lc': ('xcvr', {'family': 'sfp', 'iface': 'lc'}),
    'xcvr-sfp-dac': ('xcvr', {'family': 'sfp', 'iface': 'dac'}),
    'xcvr-qsfp-lc': ('xcvr', {'family': 'qsfp', 'iface': 'lc'}),
    'xcvr-qsfp-mpo': ('xcvr', {'family': 'qsfp', 'iface': 'mpo'}),
    'xcvr-qsfp-dac': ('xcvr', {'family': 'qsfp', 'iface': 'dac'}),
    'mikrotik-splusrj10': ('mikrotik-splusrj10', {}),
})


def _cisco_stack_cable(out, label, length_m, family, turns=0, coil_diameter_mm=None):
    """Dedicated posed visual for one orderable C9300 stacking cable SKU.

    Stock length and the StackWise bend/coil limits are vendor facts. Cisco
    publishes neither cable OD nor connector mechanical drawings, so those
    parts are deliberately simple authored cues and are tagged UNVERIFIED in
    the catalogue. The curve centreline is dressed to the published stock
    length; a published minimum coil diameter is never undercut.
    """
    fx.Model(label.lower(), spec.c9300())  # clear all scene datablocks between isolated keys

    def material(name, colour, metallic=0.0, roughness=.72):
        mat = bpy.data.materials.new(f'{label}-{name}')
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get('Principled BSDF')
        bsdf.inputs['Base Color'].default_value = (*colour, 1)
        bsdf.inputs['Metallic'].default_value = metallic
        bsdf.inputs['Roughness'].default_value = roughness
        return mat

    rubber = material('cable-rubber', (.009, .011, .014))
    shell = material('connector-shell', (.055, .064, .072), .12, .48)
    metal = material('connector-contact', (.34, .38, .40), .72, .28)
    green = material('green-end-band', (.045, .46, .17), 0, .42)
    yellow = material('yellow-end-band', (.88, .66, .035), 0, .42)
    stack_band = material('stackwise-band', (.08, .27, .48), .05, .38)

    radius = (coil_diameter_mm or 0) * .0005
    if turns:
        if not radius:
            radius = .08  # authored relaxed StackPower service loop
        segments = turns * 96
        layer = .0028
        circle = [Vector((
            radius * math.cos(math.pi + 2 * math.pi * turns * i / segments),
            -layer * turns / 2 + layer * turns * i / segments,
            radius * math.sin(math.pi + 2 * math.pi * turns * i / segments),
        )) for i in range(segments + 1)]
        circle_length = sum((b - a).length for a, b in zip(circle, circle[1:]))
        tail = max(.025, (length_m - circle_length) / 2)
        points = [circle[0] + Vector((-tail, 0, 0)), *circle, circle[-1] + Vector((-tail, 0, 0))]
    else:
        # Short cables are shown as a relaxed arch, never a falsely tight coil.
        samples = 72
        span, rise = length_m * .72, min(.07, length_m * .19)
        points = [Vector((span * (i / samples - .5), 0, rise * math.sin(math.pi * i / samples)))
                  for i in range(samples + 1)]
        actual = sum((b - a).length for a, b in zip(points, points[1:]))
        scale = length_m / actual
        points = [p * scale for p in points]

    centreline = sum((b - a).length for a, b in zip(points, points[1:]))
    cable_data = bpy.data.curves.new(f'{label}-cable', 'CURVE')
    cable_data.dimensions = '3D'
    cable_data.resolution_u = 3
    cable_data.bevel_depth = .0045 if family == 'stackwise' else .005
    cable_data.bevel_resolution = 3
    spline = cable_data.splines.new('POLY')
    spline.points.add(len(points) - 1)
    for point, co in zip(spline.points, points):
        point.co = (*co, 1)
    cable_data.materials.append(rubber)
    cable = bpy.data.objects.new(f'{label}-cable', cable_data)
    cable['sku'] = label
    cable['stock_length_m'] = length_m
    cable['centreline_length_m'] = round(centreline, 6)
    cable['geometry_status'] = 'authored connector/OD; vendor-verified stock length'
    if coil_diameter_mm:
        cable['minimum_coiled_diameter_mm'] = coil_diameter_mm
    bpy.context.scene.collection.objects.link(cable)
    objects = [cable]

    def box(name, centre, dims, direction, mat):
        bpy.ops.mesh.primitive_cube_add(size=1, location=centre)
        obj = bpy.context.object
        obj.name = f'{label}-{name}'
        obj.scale = Vector(dims) / 2
        obj.rotation_mode = 'QUATERNION'
        obj.rotation_quaternion = Vector((1, 0, 0)).rotation_difference(Vector(direction).normalized())
        obj.data.materials.append(mat)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        objects.append(obj)
        return obj

    start_tangent = (points[1] - points[0]).normalized()
    end_tangent = (points[-1] - points[-2]).normalized()
    connector = (.038, .030, .018) if family == 'stackpower' else (.035, .026, .015)
    start_centre = points[0] - start_tangent * connector[0] / 2
    end_centre = points[-1] + end_tangent * connector[0] / 2
    box('connector-a', start_centre, connector, start_tangent, shell)
    box('connector-b', end_centre, connector, end_tangent, shell)
    band_a, band_b = ((green, yellow) if family == 'stackpower' else (stack_band, stack_band))
    band_dims = (.008, connector[1] * 1.05, connector[2] * 1.05)
    box('end-band-a', points[0] - start_tangent * .005, band_dims, start_tangent, band_a)
    box('end-band-b', points[-1] + end_tangent * .005, band_dims, end_tangent, band_b)
    contact_dims = (.003, connector[1] * .68, connector[2] * .68)
    box('contact-a', points[0] - start_tangent * (connector[0] + .0015), contact_dims, start_tangent, metal)
    box('contact-b', points[-1] + end_tangent * (connector[0] + .0015), contact_dims, end_tangent, metal)
    fx.export(objects, out)


MODULE_BUILDERS.update({
    'stack-t1-50cm': ('cisco-stack-cable', {'label': 'STACK-T1-50CM', 'length_m': .5, 'family': 'stackwise'}),
    'stack-t1-1m': ('cisco-stack-cable', {'label': 'STACK-T1-1M', 'length_m': 1.0, 'family': 'stackwise',
                                          'turns': 2, 'coil_diameter_mm': 132}),
    'stack-t1-3m': ('cisco-stack-cable', {'label': 'STACK-T1-3M', 'length_m': 3.0, 'family': 'stackwise',
                                          'turns': 5, 'coil_diameter_mm': 182}),
    'cab-spwr-30cm': ('cisco-stack-cable', {'label': 'CAB-SPWR-30CM', 'length_m': .3, 'family': 'stackpower'}),
    'cab-spwr-150cm': ('cisco-stack-cable', {'label': 'CAB-SPWR-150CM', 'length_m': 1.5, 'family': 'stackpower',
                                             'turns': 2}),
    'ex4400-em-4s': ('juniper-ex4400-em', {'label': 'EX4400-EM-4S', 'port_kind': 'sfp',
                                           'width': 74, 'height': 32, 'depth': 55}),
    'ex4400-em-4y': ('juniper-ex4400-em', {'label': 'EX4400-EM-4Y', 'port_kind': 'sfp',
                                           'width': 74, 'height': 32, 'depth': 55}),
    'ex4400-em-1c': ('juniper-ex4400-em', {'label': 'EX4400-EM-1C', 'port_kind': 'qsfp',
                                           'width': 74, 'height': 32, 'depth': 55}),
})
_MODULE_FUNCS = {
    'board': _board_module, 'ebm': _ebm_module, 'bp72': _cyberpower_72v60a_ebm,
    'bpe72': _cyberpower_72v60a_ebm,
    'eaton9pxebm': _eaton_9px_ebm_module,
    'rect': _rect_module,
    'vertiv-esure': _vertiv_esure_module,
    'dpr2900b': _delta_dpr2900b_module, 'nmc': _nmc_module,
    'networkm3': _network_m3_module, 'ap9641': _ap9641_module,
    'rdu120': _rdu120_module, 'rmcard205': _rmcard205_module,
    'huawei-pm30k': _huawei_pm30k_module,
    'delta-dph20': _delta_dph20_module,
    'extreme-slx-psu': _extreme_slx9740_psu,
    'extreme-slx-fan': _extreme_slx9740_fan,
    'cisco-c9300-psu': _cisco_c9300_psu,
    'cisco-c9300-fan': _cisco_c9300_fan,
    'mikrotik-up1302c12': _mikrotik_up1302c12,
    'ale-os6560-bppx': _ale_os6560_bppx,
    'juniper-ex4400-1600w': _juniper_ex4400_1600w_psu,
    'raisecom-rpd2151': _raisecom_rpd2151,
    'raisecom-fans381': _raisecom_fans381,
    'zte-9900-psu': _zte_9900_psu,
    'zte-9900-fan': _zte_9900_fan,
    'ocp-nic-sff': _ocp_nic_sff,
    'xcvr': _xcvr_module,
    'mikrotik-splusrj10': _mikrotik_splusrj10,
    'cisco-stack-cable': _cisco_stack_cable,
    'juniper-ex4400-em': _juniper_ex4400_em,
}


def build_module_assets(out_dir, only=()):
    """Returns the module keys that failed (each failure is isolated)."""
    failed = []
    for key, args in MODULE_BUILDERS.items():
        if not only or key in only:
            out = os.path.join(out_dir, f'{key}.glb')
            call = (lambda: _MODULE_FUNCS[args[0]](out, **args[1])) if args[0] in _MODULE_FUNCS else (lambda: _module(out, *args))
            if not fx.isolated(key, call):
                failed.append(key)
    return failed
