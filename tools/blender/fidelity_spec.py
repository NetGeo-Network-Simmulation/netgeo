"""Fidelity standard: pure data shared by the texture script and the Blender builders.

No bpy and no PIL in here, so `fidelity_textures.py` (PIL, system Python) and
`fidelity.py` (bpy) read exactly the same port coordinates, skins and palette.
All lengths are millimetres; +x is right and +z is up as seen from the face
being described (front, or rear viewed from behind is mirrored by `uv_*`).
See FIDELITY.md for the rules.
"""
import math

# ---------------------------------------------------------------------------
# Palette atlas: one 16x4 grid of swatches shared by every small part of a
# model. A face points all its UVs at one swatch centre, so a whole device's
# connectors, LEDs, screws and modules collapse into ONE draw call while still
# carrying per-part colour, roughness, metalness and emission (glTF
# baseColor / metallicRoughness / emissive textures).
#   name: (sRGB colour, roughness, metalness, emissive sRGB or None)
# ---------------------------------------------------------------------------
PALETTE = {
    'nickel': ((176, 180, 184), .34, .60, None),
    'nickel-dark': ((112, 116, 120), .40, .60, None),
    'cage': ((150, 154, 160), .38, .60, None),
    'cage-spring': ((196, 200, 205), .30, .65, None),
    'cavity': ((12, 13, 15), .90, 0, None),
    'cavity-wall': ((24, 26, 29), .85, 0, None),
    'jack-plastic': ((30, 31, 34), .55, 0, None),
    'jack-tongue': ((52, 54, 58), .55, 0, None),
    'contact-gold': ((200, 154, 62), .30, .60, None),
    'card-slot': ((8, 8, 9), .90, 0, None),
    'usb-blue': ((26, 96, 196), .50, 0, None),
    'usb-black': ((22, 22, 24), .55, 0, None),
    'usb-white': ((214, 214, 210), .55, 0, None),
    'console-blue': ((92, 172, 214), .50, 0, None),
    'led-off': ((18, 28, 22), .30, 0, None),
    'led-green': ((26, 150, 64), .30, 0, (70, 255, 120)),
    'led-amber': ((200, 130, 16), .30, 0, (255, 170, 30)),
    'led-blue': ((20, 90, 220), .30, 0, (60, 150, 255)),
    'led-red': ((190, 30, 24), .30, 0, (255, 60, 40)),
    'button': ((142, 144, 148), .50, .30, None),
    'screw': ((170, 172, 176), .45, .65, None),
    'screw-slot': ((40, 42, 45), .60, .30, None),
    'ear-silver': ((184, 187, 191), .42, .55, None),
    'ear-white': ((232, 231, 226), .55, 0, None),
    'ear-edge': ((120, 123, 128), .50, .50, None),
    'psu-body': ((44, 46, 50), .50, .40, None),
    'psu-handle': ((18, 18, 20), .60, 0, None),
    'psu-label': ((218, 218, 214), .70, 0, None),
    'fan-blade': ((20, 21, 23), .55, 0, None),
    'fan-grille': ((60, 62, 66), .45, .55, None),
    'fan-hub': ((86, 88, 92), .45, .50, None),
    'blank-plate': ((52, 55, 60), .55, .40, None),
    'pull-blue': ((30, 112, 224), .55, 0, None),
    'pull-orange': ((232, 120, 24), .55, 0, None),
    'pull-black': ((28, 28, 30), .55, 0, None),
    'transceiver': ((120, 124, 130), .38, .60, None),
    'bore': ((6, 8, 10), .20, 0, None),
    'sticker': ((228, 228, 222), .75, 0, None),
    'rubber': ((24, 24, 26), .85, 0, None),
    'iec-body': ((16, 16, 18), .60, 0, None),
    'pin': ((190, 192, 196), .35, .70, None),
}
PAL_COLS, PAL_ROWS = 16, 4


def swatch_uv(name):
    """Blender-style (u, v) at the centre of a palette swatch (v measured from the bottom)."""
    i = list(PALETTE).index(name)
    return ((i % PAL_COLS + .5) / PAL_COLS, 1 - (i // PAL_COLS + .5) / PAL_ROWS)


# ---------------------------------------------------------------------------
# Vendor skins. Colours are sRGB 0-255; roughness/metal are the PBR values of
# the textured face plate (`face_*`) and of the plain powder-coat shell.
# `ear` / `ink` / `accent` / `font` / `logo` drive texture drawing and ears.
# ---------------------------------------------------------------------------
SKINS = {
    'arista': {
        'shell': (214, 215, 210), 'shell_rough': .52, 'shell_metal': .28,
        'face': (226, 227, 222), 'face_rough': .46, 'face_metal': .24,
        'rear': (194, 196, 194), 'top': (208, 210, 206), 'brushed': .010,
        'ink': (34, 39, 43), 'ink_dim': (90, 96, 100), 'accent': (36, 91, 136),
        'ear': 'ear-white', 'font': 'arialbd', 'logo': 'arista', 'logo_aspect': 4.2,
    },
    'cisco': {
        'shell': (34, 36, 40), 'shell_rough': .58, 'shell_metal': .30,
        'face': (46, 50, 56), 'face_rough': .40, 'face_metal': .32,
        'rear': (78, 82, 88), 'top': (60, 64, 70), 'brushed': .020,
        'ink': (238, 241, 243), 'ink_dim': (156, 164, 172), 'accent': (4, 159, 217),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'cisco', 'logo_aspect': 2.9,
    },
    'mikrotik': {
        'shell': (196, 196, 191), 'shell_rough': .50, 'shell_metal': .35,
        'face': (206, 206, 201), 'face_rough': .45, 'face_metal': .30,
        'rear': (176, 176, 172), 'top': (200, 200, 195), 'brushed': .012,
        'ink': (28, 29, 31), 'ink_dim': (96, 98, 100), 'accent': (224, 28, 52),
        'ear': 'ear-white', 'font': 'arialbd', 'logo': 'mikrotik', 'logo_aspect': 4.2,
    },
    'ruckus': {
        'shell': (26, 27, 30), 'shell_rough': .62, 'shell_metal': .30,
        'face': (36, 38, 42), 'face_rough': .38, 'face_metal': .34,
        'rear': (58, 60, 65), 'top': (44, 46, 50), 'brushed': .020,
        'ink': (240, 241, 243), 'ink_dim': (150, 154, 160), 'accent': (244, 112, 28),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'ruckus', 'logo_aspect': 4.4,
    },
}

ATLAS_W = 1024          # compact vendor atlas; still ~2.3 px/mm on a 445 mm faceplate
TOP_PX_PER_MM = 1.5     # the top plate is only seen obliquely, so it gets less texture


def atlas(sku):
    """Pixel regions (x, y, w, h; y from the top) of the front, rear and top plates."""
    s = ATLAS_W / sku['W']
    fh = math.ceil(sku['H'] * s)
    tw, th = round(sku['W'] * TOP_PX_PER_MM), round(sku['L'] * TOP_PX_PER_MM)
    height = -(-(2 * fh + th) // 4) * 4
    return {'size': (ATLAS_W, height), 's': s,
            'front': (0, 0, ATLAS_W, fh), 'rear': (0, fh, ATLAS_W, fh), 'top': (0, 2 * fh, tw, th)}


def _uv(sku, region, a, b):
    """a: 0..1 left->right, b: 0..1 top->bottom inside `region` -> Blender UV."""
    at = atlas(sku)
    x, y, w, h = at[region]
    aw, ah = at['size']
    return ((x + a * w) / aw, 1 - (y + b * h) / ah)


def uv_front(sku, x, z):
    return _uv(sku, 'front', (x + sku['W'] / 2) / sku['W'], (sku['H'] / 2 - z) / sku['H'])


def uv_rear(sku, x, z):      # seen from behind, so x runs the other way
    return _uv(sku, 'rear', (sku['W'] / 2 - x) / sku['W'], (sku['H'] / 2 - z) / sku['H'])


def uv_top(sku, x, y):       # seen from above, front edge at the bottom of the image
    # `yc`: y of the top plate's centre when the chassis is not centred on y=0 (C9300 has a 40 mm PSU overhang);
    # without it the front strip maps outside 0..1 and wraps onto the front-face atlas.
    return _uv(sku, 'top', (x + sku['W'] / 2) / sku['W'], (sku['L'] / 2 - (y - sku.get('yc', 0))) / sku['L'])


# ---------------------------------------------------------------------------
# SKU layouts. Port coordinates here ARE the click-to-connect contract: they
# match the anchors in frontend/src/lib/three/rack3d.ts (and the ordinal
# order of the pack's interface list). Silkscreen numbers follow the same
# ordinals so the picture never disagrees with what a click selects.
# ---------------------------------------------------------------------------
def _numbers(front, pts, start=1, size=1.7, zoff=17.6, slit_off=14.7, slit_w=3.0, label=None):
    """Port numbers above the top row / below the bottom row, plus an LED slit each."""
    for i, (x, z) in enumerate(pts):
        up = z > 0
        front.append(('text', x, zoff if up else -zoff, label(i) if label else str(start + i), size, 'c', 'ink'))
        if slit_w:
            front.append(('slit', x, slit_off if up else -slit_off, slit_w, .8))


def _bracket(front, x0, x1, z, tick=1.2, w=.35):
    s = 1 if z > 0 else -1
    front += [('line', x0, z, x1, z, w, 'ink_dim'),
              ('line', x0, z, x0, z - s * tick, w, 'ink_dim'),
              ('line', x1, z, x1, z - s * tick, w, 'ink_dim')]


def c9300():
    W, H, L = 445, 44, 405
    rj45 = [(-172 + c * 12.9, (8.2, -8.2)[r]) for r in range(2) for c in range(24)]
    sfpp = [(158 + c * 15.2, (8., -8.)[r]) for r in range(2) for c in range(4)]
    front = [('logo', 'cisco', -218, 17.2, 5.0), ('text', -202.5, 17.2, 'Catalyst 9300 Series', 1.8, 'l', 'ink')]
    _numbers(front, rj45)
    for g in range(2):
        for s in (1, -1):
            _bracket(front, rj45[g * 12][0] - 5.6 + g * .5, rj45[g * 12 + 11][0] + 5.6 - (1 - g) * .5, s * 19.9)
    for x, name in zip((-216, -208, -200, -192, -184), ('SYST', 'ACTV', 'STCK', 'POE', 'BCN')):
        front.append(('text', x, 3.4, name, 1.35, 'c', 'ink_dim'))
    front += [('text', -216, -14.2, 'MODE', 1.4, 'c', 'ink_dim'), ('text', -207, -14.2, 'CONSOLE', 1.4, 'c', 'ink_dim'),
              ('text', -194, -14.2, 'USB', 1.4, 'c', 'ink_dim'), ('line', -180.6, -19, -180.6, 19, .3, 'ink_dim')]
    front += [('rect', 146.5, -18, 215.5, 18, 'face_inset'),
              ('text', 181, 0, 'C9300-NM-8X', 1.9, 'c', 'ink_dim')]
    for i, (x, z) in enumerate(sfpp):
        front.append(('text', x, 14.4 if z > 0 else -14.4, f'1/1/{i + 1}', 1.35, 'c', 'ink'))
    rear = [('text', -183, 17.6, 'FAN', 1.6, 'c', 'ink'), ('text', -133, 17.6, 'FAN', 1.6, 'c', 'ink'),
            ('text', -83, 17.6, 'FAN', 1.6, 'c', 'ink'),
            ('text', -50, 15.2, 'CONSOLE', 1.3, 'c', 'ink'), ('text', -37, 15.2, 'MGMT', 1.3, 'c', 'ink'),
            ('text', -23, 15.2, 'USB 3.0', 1.3, 'c', 'ink'), ('text', -50, -15.2, 'BEACON', 1.3, 'c', 'ink'),
            ('text', 9.5, 15.2, 'STACKWISE-480', 1.3, 'c', 'ink'), ('text', 41, 15.2, 'STACKPOWER', 1.3, 'c', 'ink')]
    top = [('vents', -190, -150, 190, -20, 6, 3.0, 'slot'), ('vents', -190, 20, 190, 160, 6, 3.0, 'slot'),
           ('rect', 70, -120, 165, -80, 'sticker'), ('text', 117.5, -100, 'Catalyst 9300-48P', 2.4, 'c', 'ink_dark')]
    return {'prefix': 'c9300', 'skin': 'cisco', 'W': W, 'H': H, 'L': L, 'yc': -20.,
            'rj45': rj45, 'sfpp': sfpp, 'front': front, 'rear': rear, 'top': top}


def ccr2116():
    W, H, L = 443, 44, 199
    sfp = [(x, 0.) for x in (-190, -174.5, -159, -143.5)]
    eth = [(-111 + c * 15, (8.2, -8.2)[r]) for c in range(6) for r in range(2)]
    front = [('logo', 'mikrotik', 112, -9.5, 6.4), ('text', 112, 11, 'CCR2116-12G-4S+', 5.2, 'l', 'ink'),
             ('text', 112, 3.6, 'Cloud Core Router', 2.4, 'l', 'ink_dim'), ('line', 112, -1.6, 214, -1.6, .45, 'accent')]
    _numbers(front, eth, zoff=15.9, slit_w=0)
    for i, (x, z) in enumerate(sfp):
        front.append(('text', x, 6.9, f'SFP+{i + 1}', 1.5, 'c', 'ink'))
    _bracket(front, -197.5, -136.5, 11.4)
    front += [('text', -167, 14.2, 'SFP+', 1.7, 'c', 'ink_dim'),
              ('frame', -120, -19.6, -30.6, 19.6, .35, 'ink_dim'),
              ('text', -75, 19.3, 'ETHERNET', 1.5, 'c', 'ink_dim'),
              ('text', -6, 15.9, 'MGMT', 1.5, 'c', 'ink'), ('text', 13, 15.9, 'CONSOLE', 1.5, 'c', 'ink'),
              ('text', 32, 15.9, 'USB', 1.5, 'c', 'ink'), ('text', 92, -14.6, 'MODE', 1.3, 'c', 'ink_dim')]
    for x, name in zip((48, 58, 68, 78), ('PWR1', 'PWR2', 'FAULT', 'USER')):
        front.append(('text', x, -14.6, name, 1.3, 'c', 'ink_dim'))
    rear = [('text', -156, 19.4, 'PSU1', 1.5, 'c', 'ink'), ('text', -95, 19.4, 'PSU2', 1.5, 'c', 'ink')]
    top = [('vents', -205, -90, 55, 90, 6.5, 3.2, 'slot'),
           ('rect', 15, 20, 100, 50, 'sticker'), ('text', 57, 35, 'CCR2116-12G-4S+', 3.0, 'c', 'ink_dark')]
    return {'prefix': 'ccr2116', 'skin': 'mikrotik', 'W': W, 'H': H, 'L': L,
            'sfp': sfp, 'eth': eth, 'front': front, 'rear': rear, 'top': top}


def icx7850():
    W, H, L = 440, 43.7, 444.5
    q = [(-147.5 + (i // 2) * 19, (8.2, -8.2)[i % 2]) for i in range(32)]
    front = [('logo', 'ruckus', 158, 9.0, 7.0), ('text', 158, -3.5, 'ICX 7850-32Q', 4.4, 'l', 'ink'),
             ('line', 158, -8.2, 214, -8.2, .55, 'accent'), ('text', 158, -13.6, '32x 100GbE QSFP28', 2.0, 'l', 'ink_dim')]
    _numbers(front, q, slit_off=14.5, slit_w=5.0)
    for g in range(4):
        for s in (1, -1):
            _bracket(front, q[g * 8][0] - 9.4, q[g * 8 + 7][0] + 9.4, s * 20.3)
    front += [('text', -208, 15.8, 'PWR', 1.35, 'c', 'ink_dim'), ('text', -198, 15.8, 'DIAG', 1.35, 'c', 'ink_dim'),
              ('text', -208, 1.3, 'MGMT', 1.4, 'c', 'ink_dim'), ('text', -192, 1.3, 'CONSOLE', 1.4, 'c', 'ink_dim'),
              ('text', -208, -14.7, 'USB', 1.4, 'c', 'ink_dim'), ('text', -193, -14.7, 'CONSOLE', 1.4, 'c', 'ink_dim'),
              ('text', -177, -14.7, 'RST', 1.4, 'c', 'ink_dim'), ('line', -160.8, -19, -160.8, 19, .3, 'ink_dim')]
    rear = [('text', -170, 20.2, 'PSU 1', 1.6, 'c', 'ink'), ('text', -95, 20.2, 'PSU 2', 1.6, 'c', 'ink')]
    rear += [('text', -30 + i * 40, 20.2, f'FAN {i + 1}', 1.5, 'c', 'ink') for i in range(6)]
    top = [('vents', -200, -150, 200, 150, 7, 3.4, 'slot'),
           ('rect', 120, -190, 205, -150, 'sticker'), ('text', 162.5, -170, 'ICX 7850-32Q', 2.6, 'c', 'ink_dark')]
    return {'prefix': 'ruckus-icx7850', 'skin': 'ruckus', 'W': W, 'H': H, 'L': L,
            'qsfp': q, 'front': front, 'rear': rear, 'top': top}


def _grid(count, cols, x0, x1, z=0):
    rows = math.ceil(count / cols)
    return [(x0 + (x1 - x0) * (i % cols) / max(cols - 1, 1),
             z + (rows - 1 - 2 * (i // cols)) * 6.2) for i in range(count)]


def _rack(prefix, skin, W, H, L, model, ports, rear_frus=None, bays=()):
    front = [('logo', skin, -W / 2 + 12, H / 2 - 7, 5.0),
             ('text', W / 2 - 10, H / 2 - 7, model, 2.1, 'r', 'ink')]
    rear = []
    for kind, pts in ports.items():
        for i, (x, z) in enumerate(pts, 1):
            front.append(('text', x, z + (6.8 if z >= 0 else -6.8), str(i), 1.15, 'c', 'ink_dim'))
    top = [('vents', -W * .42, -L * .34, W * .42, L * .34, 7, 3.0, 'slot')]
    return {'prefix': prefix, 'skin': skin, 'W': W, 'H': H, 'L': L, 'ports': ports,
            'front': front, 'rear': rear, 'top': top, 'rear_frus': rear_frus or {}, 'bays': bays}


def arista_7050sx3():
    return _rack('arista-7050sx3', 'arista', 440, 44, 468, '7050SX3-48YC8C',
                 {'sfp28': _grid(48, 24, -185, 100), 'qsfp': _grid(8, 4, 128, 192)},
                 {'psu': (-174, -98), 'fan': (12, 62)})


def arista_7050cx3():
    return _rack('arista-7050cx3', 'arista', 440, 44, 406.4, '7050CX3-32C',
                 {'qsfp': _grid(32, 16, -175, 112), 'sfp': _grid(2, 2, 152, 170)},
                 {'psu': (-174, -98), 'fan': (10, 56, 102, 148)})


SKUS = {
    'c9300': c9300, 'ccr2116': ccr2116, 'icx7850': icx7850,
    'arista-7050sx3': arista_7050sx3, 'arista-7050cx3': arista_7050cx3,
}
