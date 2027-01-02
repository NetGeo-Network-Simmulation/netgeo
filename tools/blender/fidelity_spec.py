"""Fidelity standard: pure data shared by the texture script and the Blender builders.

No bpy and no PIL in here, so `fidelity_textures.py` (PIL, system Python) and
`fidelity.py` (bpy) read exactly the same port coordinates, skins and palette.
All lengths are millimetres; +x is right and +z is up as seen from the face
being described (front, or rear viewed from behind is mirrored by `uv_*`).
See FIDELITY.md for the rules.
"""
import glob
import json
import math
import os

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
    'cavity': ((30, 32, 36), .90, 0, None),
    'cavity-wall': ((66, 69, 75), .70, .15, None),  # lit enough that jack/cage openings read in a front view
    'jack-plastic': ((30, 31, 34), .55, 0, None),
    'jack-tongue': ((92, 94, 100), .55, 0, None),
    'tab-red': ((190, 28, 32), .50, 0, None),
    'contact-gold': ((228, 178, 74), .28, .70, None),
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
    'drive-caddy': ((34, 37, 41), .48, .38, None),
    'drive-latch': ((154, 160, 166), .38, .48, None),
    'drive-handle': ((70, 74, 80), .52, .30, None),
    'pull-blue': ((30, 112, 224), .55, 0, None),
    'pull-orange': ((232, 120, 24), .55, 0, None),
    'pull-black': ((28, 28, 30), .55, 0, None),
    'transceiver': ((120, 124, 130), .38, .60, None),
    'bore': ((6, 8, 10), .20, 0, None),
    'sticker': ((228, 228, 222), .75, 0, None),
    'rubber': ((24, 24, 26), .85, 0, None),
    'iec-body': ((16, 16, 18), .60, 0, None),
    'pin': ((190, 192, 196), .35, .70, None),
    'ear-black': ((28, 29, 32), .50, .35, None),
    # Exposed management/line-card PCB substrate. Kept non-emissive and at the
    # end of the atlas so adding it cannot move any established swatch UV.
    'pcb-green': ((27, 92, 63), .58, 0, None),
    'pull-green': ((74, 190, 34), .48, .08, None),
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
    'nokia': {
        'shell': (180, 183, 184), 'shell_rough': .46, 'shell_metal': .42,
        'face': (205, 208, 207), 'face_rough': .42, 'face_metal': .34,
        'rear': (110, 114, 116), 'top': (191, 194, 194), 'brushed': .014,
        'ink': (36, 42, 48), 'ink_dim': (96, 102, 106), 'accent': (18, 82, 156),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'nokia', 'logo_aspect': 4.6,
    },
    'dzs': {
        # Velocity V14 official product photography shows the shelf, rack ears,
        # fan cover and cable-management tray in the same saturated blue.
        'shell': (28, 76, 132), 'shell_rough': .55, 'shell_metal': .34,
        'face': (36, 91, 151), 'face_rough': .48, 'face_metal': .30,
        'rear': (45, 68, 91), 'top': (31, 79, 135), 'brushed': .010,
        'ink': (242, 246, 250), 'ink_dim': (194, 210, 226), 'accent': (111, 179, 224),
        'ear': 'pull-blue', 'font': 'arialbd', 'logo': 'dzs', 'logo_aspect': 2.8,
    },
    'iskratel': {
        # Current Kontron photography shows a galvanized/brushed shelf with
        # Iskratel's bright green ejectors and centre switching blades.
        'shell': (187, 190, 188), 'shell_rough': .43, 'shell_metal': .52,
        'face': (198, 201, 198), 'face_rough': .40, 'face_metal': .48,
        'rear': (137, 141, 140), 'top': (194, 197, 195), 'brushed': .020,
        'ink': (82, 84, 88), 'ink_dim': (111, 114, 116), 'accent': (78, 190, 32),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'iskratel', 'logo_aspect': 4.7,
    },
    'raisecom': {
        # Current ISCOM6800E photography: galvanized silver card cage, black
        # top cover/rack ears and a restrained orange Raisecom accent.
        'shell': (57, 59, 59), 'shell_rough': .54, 'shell_metal': .30,
        'face': (178, 181, 180), 'face_rough': .42, 'face_metal': .48,
        'rear': (98, 101, 101), 'top': (53, 55, 55), 'brushed': .018,
        'ink': (39, 41, 42), 'ink_dim': (91, 94, 95), 'accent': (224, 87, 30),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'raisecom', 'logo_aspect': 4.8,
    },
    'juniper': {
        'shell': (177, 181, 184), 'shell_rough': .42, 'shell_metal': .46,
        'face': (78, 82, 86), 'face_rough': .40, 'face_metal': .35,
        'rear': (58, 61, 65), 'top': (184, 188, 190), 'brushed': .014,
        'ink': (241, 243, 244), 'ink_dim': (174, 180, 184), 'accent': (92, 166, 46),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'juniper', 'logo_aspect': 4.4,
    },
    'huawei': {
        'shell': (188, 190, 188), 'shell_rough': .48, 'shell_metal': .38,
        'face': (218, 219, 216), 'face_rough': .44, 'face_metal': .30,
        'rear': (132, 135, 136), 'top': (202, 204, 201), 'brushed': .012,
        'ink': (44, 47, 48), 'ink_dim': (105, 108, 109), 'accent': (198, 18, 38),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'huawei', 'logo_aspect': 4.0,
    },
    'ruckus': {
        'shell': (26, 27, 30), 'shell_rough': .62, 'shell_metal': .30,
        'face': (36, 38, 42), 'face_rough': .38, 'face_metal': .34,
        'rear': (58, 60, 65), 'top': (44, 46, 50), 'brushed': .020,
        'ink': (240, 241, 243), 'ink_dim': (150, 154, 160), 'accent': (244, 112, 28),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'ruckus', 'logo_aspect': 4.4,
    },
    'fortinet': {
        'shell': (44, 46, 50), 'shell_rough': .60, 'shell_metal': .32,
        'face': (56, 59, 64), 'face_rough': .42, 'face_metal': .30,
        'rear': (86, 90, 96), 'top': (60, 63, 68), 'brushed': .016,
        'ink': (238, 240, 242), 'ink_dim': (152, 158, 164), 'accent': (238, 49, 36),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'fortinet', 'logo_aspect': 4.6,
    },
    'paloalto': {
        'shell': (46, 49, 54), 'shell_rough': .56, 'shell_metal': .34,
        'face': (64, 68, 74), 'face_rough': .40, 'face_metal': .32,
        'rear': (92, 96, 102), 'top': (68, 72, 78), 'brushed': .018,
        'ink': (240, 242, 244), 'ink_dim': (158, 164, 170), 'accent': (250, 88, 45),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'paloalto', 'logo_aspect': 5.0,
    },
    'ubiquiti': {
        'shell': (178, 182, 186), 'shell_rough': .40, 'shell_metal': .58,
        'face': (192, 195, 198), 'face_rough': .36, 'face_metal': .50,
        'rear': (150, 154, 158), 'top': (184, 188, 192), 'brushed': .012,
        'ink': (52, 56, 62), 'ink_dim': (112, 118, 124), 'accent': (0, 111, 255),
        'ear': 'ear-silver', 'font': 'arial', 'logo': 'ubiquiti', 'logo_aspect': 4.2,
    },
    'ubiquiti-ap': {
        'shell': (238, 238, 234), 'shell_rough': .55, 'shell_metal': 0.0,
        'face': (242, 242, 239), 'face_rough': .50, 'face_metal': 0.0,
        'rear': (226, 226, 222), 'top': (242, 242, 239), 'brushed': 0,
        'ink': (52, 56, 62), 'ink_dim': (150, 154, 158), 'accent': (0, 111, 255),
        'ear': 'ear-white', 'font': 'arial', 'logo': 'ubiquiti', 'logo_aspect': 4.2,
    },
    'aruba': {
        'shell': (30, 32, 35), 'shell_rough': .62, 'shell_metal': .30,
        'face': (40, 42, 46), 'face_rough': .40, 'face_metal': .30,
        'rear': (72, 75, 80), 'top': (46, 48, 52), 'brushed': .016,
        'ink': (240, 242, 244), 'ink_dim': (150, 154, 160), 'accent': (255, 131, 0),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'aruba', 'logo_aspect': 3.4,
    },
    'tplink': {
        'shell': (30, 32, 36), 'shell_rough': .60, 'shell_metal': .32,
        'face': (44, 47, 52), 'face_rough': .42, 'face_metal': .30,
        'rear': (78, 82, 88), 'top': (52, 55, 60), 'brushed': .016,
        'ink': (238, 241, 243), 'ink_dim': (154, 162, 170), 'accent': (46, 182, 200),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'tplink', 'logo_aspect': 4.0,
    },
    'netgear': {
        'shell': (26, 28, 30), 'shell_rough': .60, 'shell_metal': .32,
        'face': (40, 42, 45), 'face_rough': .42, 'face_metal': .30,
        'rear': (74, 77, 82), 'top': (48, 50, 54), 'brushed': .016,
        'ink': (238, 241, 243), 'ink_dim': (152, 158, 164), 'accent': (112, 190, 62),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'netgear', 'logo_aspect': 4.0,
    },
    'dlink': {
        'shell': (34, 36, 40), 'shell_rough': .58, 'shell_metal': .32,
        'face': (52, 55, 60), 'face_rough': .42, 'face_metal': .30,
        'rear': (84, 88, 94), 'top': (60, 63, 68), 'brushed': .016,
        'ink': (240, 242, 244), 'ink_dim': (158, 164, 170), 'accent': (0, 150, 214),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'dlink', 'logo_aspect': 4.0,
    },
    'zyxel': {
        'shell': (22, 23, 26), 'shell_rough': .60, 'shell_metal': .34,
        'face': (32, 34, 37), 'face_rough': .40, 'face_metal': .32,
        'rear': (70, 73, 78), 'top': (40, 42, 46), 'brushed': .018,
        'ink': (240, 242, 244), 'ink_dim': (150, 156, 162), 'accent': (238, 118, 35),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'zyxel', 'logo_aspect': 4.0,
    },
    'ruckus-ap': {
        'shell': (238, 238, 234), 'shell_rough': .55, 'shell_metal': 0.0,
        'face': (243, 243, 240), 'face_rough': .50, 'face_metal': 0.0,
        'rear': (226, 226, 222), 'top': (243, 243, 240), 'brushed': 0,
        'ink': (40, 44, 48), 'ink_dim': (120, 124, 128), 'accent': (244, 112, 28),
        'ear': 'ear-white', 'font': 'arialbd', 'logo': 'ruckus', 'logo_aspect': 4.4, 'logo_backing': True,
    },
    'h3c': {
        'shell': (50, 54, 58), 'shell_rough': .56, 'shell_metal': .34,
        'face': (74, 79, 84), 'face_rough': .42, 'face_metal': .30,
        'rear': (104, 108, 114), 'top': (64, 68, 73), 'brushed': .016,
        'ink': (242, 244, 245), 'ink_dim': (176, 182, 188), 'accent': (225, 38, 47),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'h3c', 'logo_aspect': 4.0,
    },
    'allied': {
        'shell': (46, 50, 54), 'shell_rough': .56, 'shell_metal': .34,
        'face': (68, 72, 76), 'face_rough': .42, 'face_metal': .30,
        'rear': (100, 104, 108), 'top': (58, 62, 66), 'brushed': .016,
        'ink': (242, 244, 245), 'ink_dim': (172, 178, 184), 'accent': (0, 158, 86),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'allied', 'logo_aspect': 4.0,
    },
    'fs': {
        'shell': (24, 26, 29), 'shell_rough': .60, 'shell_metal': .32,
        'face': (38, 41, 45), 'face_rough': .40, 'face_metal': .32,
        'rear': (76, 80, 86), 'top': (46, 49, 53), 'brushed': .016,
        'ink': (240, 242, 244), 'ink_dim': (156, 162, 168), 'accent': (0, 156, 98),
        'ear': 'ear-black', 'font': 'arialbd', 'logo': 'fs', 'logo_aspect': 4.0,
    },
    'moxa': {
        'shell': (36, 40, 43), 'shell_rough': .58, 'shell_metal': .36,
        'face': (50, 55, 59), 'face_rough': .42, 'face_metal': .32,
        'rear': (86, 91, 96), 'top': (58, 63, 67), 'brushed': .016,
        'ink': (240, 242, 244), 'ink_dim': (162, 168, 174), 'accent': (222, 86, 36),
        'ear': 'ear-silver', 'font': 'arialbd', 'logo': 'moxa', 'logo_aspect': 4.0,
    },
    'zte': {
        'shell': (214, 215, 212), 'shell_rough': .50, 'shell_metal': .30,
        'face': (230, 231, 228), 'face_rough': .46, 'face_metal': .24,
        'rear': (156, 158, 158), 'top': (218, 220, 217), 'brushed': .010,
        'ink': (42, 46, 48), 'ink_dim': (102, 106, 108), 'accent': (21, 92, 160),
        'ear': 'ear-white', 'font': 'arialbd', 'logo': 'zte', 'logo_aspect': 2.8,
    },
}
# Official-photo finishes for single SKUs (FG-120G is white; PA-3410 front plate is light grey with dark port frames).
SKINS['fortinet-white'] = dict(SKINS['fortinet'], shell=(226, 228, 230), face=(238, 240, 242), rear=(204, 206, 208), top=(232, 234, 236),
                               ink=(38, 40, 44), ink_dim=(108, 112, 118), ear='ear-white')
SKINS['huawei-dark'] = dict(SKINS['huawei'], shell=(40, 42, 45), face=(52, 54, 57), rear=(46, 48, 51), top=(46, 48, 51),
                           ink=(232, 234, 236), ink_dim=(150, 154, 158), ear='ear-black')
SKINS['paloalto-light'] = dict(SKINS['paloalto'], face=(218, 221, 224), rear=(150, 154, 160), ink=(34, 36, 40), ink_dim=(96, 100, 106))

# Server/storage skins use neutral authored materials and generated wordmarks;
# no vendor photography or artwork is embedded.
for _name, _face, _accent, _aspect in (
    ('dell', (36, 43, 48), (46, 154, 78), 3.4), ('lenovo', (42, 44, 47), (224, 28, 36), 4.3),
    ('supermicro', (50, 54, 58), (42, 112, 178), 5.2), ('gigabyte', (45, 48, 52), (237, 116, 25), 4.6),
    ('inspur', (48, 52, 57), (32, 112, 194), 3.7), ('qct', (52, 55, 58), (38, 151, 91), 2.5),
    ('wiwynn', (46, 50, 54), (37, 111, 184), 4.2), ('netapp', (48, 51, 55), (38, 150, 74), 3.4),
    ('ibm', (35, 38, 42), (15, 98, 254), 2.5), ('pure', (238, 238, 236), (242, 105, 33), 4.3),
    ('hitachi', (48, 50, 54), (210, 31, 45), 5.3), ('hpe', (36, 40, 44), (1, 169, 130), 3.2),
):
    SKINS[_name] = {
        'shell': tuple(max(20, c - 12) for c in _face), 'shell_rough': .58, 'shell_metal': .34,
        'face': _face, 'face_rough': .43, 'face_metal': .30,
        'rear': tuple(min(255, c + 18) for c in _face), 'top': tuple(min(255, c + 8) for c in _face),
        'brushed': .014, 'ink': (239, 241, 243) if sum(_face) < 400 else (44, 46, 48),
        'ink_dim': (156, 162, 168) if sum(_face) < 400 else (105, 108, 112),
        'accent': _accent, 'ear': 'ear-black' if sum(_face) < 400 else 'ear-white',
        'font': 'arialbd', 'logo': _name, 'logo_aspect': _aspect,
    }

# R4b firewall skins. Exact paint codes are unpublished; these authored cues
# follow the vendor's current appliance family and keep the mark separable.
for _name, _face, _accent, _aspect in (
    ('checkpoint', (25, 27, 30), (238, 10, 36), 4.2),
    ('sophos', (23, 25, 28), (220, 39, 30), 3.8),
    ('sonicwall', (24, 26, 29), (255, 102, 0), 4.5),
    ('watchguard', (73, 19, 24), (221, 36, 48), 4.7),
    ('barracuda', (27, 29, 32), (238, 46, 36), 4.5),
    ('hillstone', (30, 34, 39), (0, 114, 188), 4.3),
    ('stormshield', (31, 33, 36), (255, 106, 19), 4.6),
    ('netgate', (28, 31, 35), (245, 130, 32), 3.8),
):
    SKINS[_name] = {
        'shell': tuple(max(12, c - 8) for c in _face), 'shell_rough': .57, 'shell_metal': .34,
        'face': _face, 'face_rough': .44, 'face_metal': .30,
        'rear': tuple(min(255, c + 13) for c in _face), 'top': tuple(min(255, c + 7) for c in _face),
        'brushed': .012, 'ink': (239, 241, 243), 'ink_dim': (154, 160, 167),
        'accent': _accent, 'ear': 'ear-black', 'font': 'arialbd', 'logo': _name,
        'logo_aspect': _aspect,
    }

# R5a white-box, optical and radio skins. Paint offsets are authored cues;
# envelopes and inventory come from the pack's cited primary-source records.
for _name, _face, _accent, _aspect, _light in (
    ('edgecore', (47, 51, 55), (239, 105, 32), 4.4, False),
    ('netberg', (39, 43, 47), (43, 151, 202), 4.2, False),
    ('ufispace', (42, 45, 49), (243, 130, 35), 4.3, False),
    ('nvidia', (42, 45, 48), (118, 185, 0), 4.1, False),
    ('nvidia-dgx', (190, 178, 148), (118, 185, 0), 4.1, True),  # champagne bezel
    ('ciena', (215, 218, 220), (24, 91, 164), 3.7, True),
    ('smartoptics', (225, 227, 226), (30, 146, 192), 4.8, True),
    ('padtec', (221, 223, 222), (16, 117, 181), 4.0, True),
    ('ekinops', (190, 194, 198), (27, 95, 168), 4.3, True),
    ('fujitsu', (224, 226, 224), (224, 32, 44), 4.0, True),
    ('adtran', (218, 220, 219), (12, 115, 176), 4.0, True),
    ('ceragon', (45, 48, 52), (238, 93, 34), 4.1, False),
    ('radwin', (219, 220, 216), (226, 78, 35), 4.0, True),
    ('tarana', (207, 210, 206), (35, 116, 167), 3.8, True),
    ('mimosa', (226, 227, 223), (242, 115, 35), 4.0, True),
    ('cambium', (240, 241, 237), (0, 169, 157), 4.6, True),
    ('celestica', (33, 38, 45), (0, 120, 200), 4.6, False),
    ('ericsson', (226, 228, 229), (0, 90, 175), 4.8, True),
):
    SKINS[_name] = {
        'shell': tuple(max(18, c - 10) for c in _face), 'shell_rough': .56, 'shell_metal': .28 if _light else .36,
        'face': _face, 'face_rough': .46, 'face_metal': .18 if _light else .32,
        'rear': tuple(max(20, c - 24) for c in _face), 'top': tuple(max(20, c - 5) for c in _face),
        'brushed': .012, 'ink': (42, 46, 50) if _light else (240, 242, 244),
        'ink_dim': (104, 110, 116) if _light else (156, 162, 168),
        'accent': _accent, 'ear': 'ear-white' if _light else 'ear-black',
        'font': 'arialbd', 'logo': _name, 'logo_aspect': _aspect,
    }
SKINS['nvidia-dgx']['logo'] = 'nvidia'

# R5b ONU, RAN and wireless-AP skins. These are neutral authored paint cues;
# exact vendor paint codes are not asserted by the device records.
for _name, _face, _accent, _aspect, _light in (
    ('fiberhome', (238, 239, 236), (31, 122, 184), 4.3, True),
    ('skyworth', (242, 242, 239), (0, 126, 188), 4.4, True),
    ('glcom', (239, 240, 237), (25, 142, 92), 3.8, True),
    ('comtrend', (236, 237, 234), (29, 111, 173), 4.4, True),  # ONU: white plastic (paint unverified, RC4 r4)
    ('hitron', (44, 47, 51), (39, 143, 199), 3.9, False),
    ('actiontec', (235, 237, 235), (230, 92, 38), 4.5, True),
    ('vantiva', (235, 236, 233), (118, 72, 159), 3.8, True),
    ('humax', (34, 37, 41), (34, 142, 201), 3.7, False),
    ('benetel', (212, 215, 211), (40, 122, 168), 4.1, True),
    ('solid', (45, 48, 52), (224, 64, 50), 3.2, False),
    ('airspan', (213, 216, 212), (33, 128, 186), 4.2, True),
    ('samsung', (220, 222, 220), (32, 82, 155), 4.2, True),
    ('mavenir', (218, 220, 217), (242, 111, 31), 4.1, True),
    ('comba', (215, 218, 215), (17, 125, 176), 3.6, True),
    ('grandstream', (241, 242, 239), (45, 117, 188), 4.7, True),
    ('engenius', (240, 241, 238), (233, 107, 28), 4.0, True),
    ('araknis', (239, 240, 237), (39, 116, 171), 4.0, True),
    ('hikvision', (240, 241, 238), (213, 34, 42), 4.0, True),
    ('peplink', (239, 240, 237), (237, 123, 31), 4.0, True),
    ('tenda', (241, 242, 239), (239, 54, 45), 3.5, True),
):
    SKINS[_name] = {
        'shell': tuple(max(18, c - 10) for c in _face), 'shell_rough': .58,
        'shell_metal': .18 if _light else .34,
        'face': _face, 'face_rough': .48, 'face_metal': .10 if _light else .30,
        'rear': tuple(max(20, c - 24) for c in _face),
        'top': tuple(max(20, c - 5) for c in _face), 'brushed': .008,
        'ink': (42, 46, 50) if _light else (240, 242, 244),
        'ink_dim': (108, 113, 118) if _light else (156, 162, 168),
        'accent': _accent, 'ear': 'ear-white' if _light else 'ear-black',
        'font': 'arialbd', 'logo': _name, 'logo_aspect': _aspect,
    }

ATLAS_W = 1024          # desktop units and other small faces; the face of a flat rack unit takes twice as much
FACE_PX_PER_MM = 4      # least resolution of a front or rear on which a 1.2 mm legend can still be read
ATLAS_MAX_H = 8192      # a taller front + rear pair stands side by side
ATLAS_PAD = 24          # keep mip levels from blending silkscreen between front/rear/top regions
TOP_PX_PER_MM = 1.5     # the top plate is only seen obliquely, so it gets less texture


def atlas(sku):
    """Pixel regions (x, y, w, h; y from the top) of the front, rear and top plates."""
    # tall, narrow devices (a DIN-rail unit) take a narrower atlas so it stays small
    aw = sku.get('atlas_w', 2 * ATLAS_W if sku['W'] >= 300 and sku['H'] < 150 else ATLAS_W)
    aw = max(aw, math.ceil(sku['W'] * sku.get('face_px_mm', FACE_PX_PER_MM) / 32) * 32)
    s = aw / sku['W']
    fh = math.ceil(sku['H'] * s)
    tw, th = round(sku['W'] * TOP_PX_PER_MM), round(sku['L'] * TOP_PX_PER_MM)
    beside = 2 * fh + th > ATLAS_MAX_H
    height = -(-((1 if beside else 2) * fh + th + 3 * ATLAS_PAD) // 4) * 4
    return {'size': (2 * aw + ATLAS_PAD if beside else aw, height), 's': s,
            'front': (0, ATLAS_PAD, aw, fh),
            'rear': (aw + ATLAS_PAD, ATLAS_PAD, aw, fh) if beside else (0, 2 * ATLAS_PAD + fh, aw, fh),
            'top': (0, height - th - ATLAS_PAD // 2 if beside else 3 * ATLAS_PAD + 2 * fh, tw, th)}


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


def _group(front, silk, name, pts, label='', side=1, vertical=False, pw=12.0, ph=9.0, pad=1.4, tick=1.2):
    """Silkscreen group outline derived ONLY from its port anchors: bbox of the ports (pw x ph jack footprint) + pad.
    A bracket is drawn on `side` (+1 above / below -1; vertical: +1 right / -1 left) with the label centred on it, and the
    group is recorded in `silk` so a test can assert the bbox encloses exactly these ports."""
    x0, x1 = min(x for x, _ in pts) - pw / 2 - pad, max(x for x, _ in pts) + pw / 2 + pad
    z0, z1 = min(z for _, z in pts) - ph / 2 - pad, max(z for _, z in pts) + ph / 2 + pad
    if vertical:
        x = x1 if side > 0 else x0
        front += [('line', x, z0, x, z1, .35, 'ink_dim'), ('line', x, z0, x - side * tick, z0, .35, 'ink_dim'),
                  ('line', x, z1, x - side * tick, z1, .35, 'ink_dim')]
    else:
        z = z1 if side > 0 else z0
        _bracket(front, x0, x1, z, tick)
        if label:
            front.append(('text', (x0 + x1) / 2, z + side * 1.6, label, 1.2, 'c', 'ink_dim'))
    silk.append({'name': name, 'bbox': (x0, z0, x1, z1), 'ports': list(pts)})


def _bracket(front, x0, x1, z, tick=1.2, w=.35):
    s = 1 if z > 0 else -1
    front += [('line', x0, z, x1, z, w, 'ink_dim'),
              ('line', x0, z, x0, z - s * tick, w, 'ink_dim'),
              ('line', x1, z, x1, z - s * tick, w, 'ink_dim')]


def c9300():
    # Measured on Cisco HIG Figure 2 (https://www.cisco.com/c/dam/en/us/td/i/300001-400000/350001-360000/355001-356000/355373.jpg, 650x502 px):
    # chassis x 33..602 px = 445 mm => scale_factor 0.7821 mm/px; RJ45 column centres below are the pixel centres of the 24 jacks.
    # Numbering (HIG Figure 2 label strip, derived): odd port on the top row, even on the bottom row, so ordinal n sits in column (n-1)//2.
    W, H, L = 445, 44, 405
    S = 445 / 569
    cols = [51.5, 69.5, 87.5, 105, 123, 141, 168, 184.5, 202.5, 220, 238, 256, 282, 299.5, 317.5, 335.5, 353, 371, 397, 415, 432.5, 450.5, 468.5, 486]
    xs = [round((c - 317.5) * S, 1) for c in cols]
    rj45 = [(xs[i // 2], (7.4, -7.8)[i % 2]) for i in range(48)]
    sfpp = [(158 + c * 15.2, (8., -8.)[r]) for r in range(2) for c in range(4)]
    front = [('logo', 'cisco', -213.5, 18., 4.5)]
    _numbers(front, rj45)
    front[:] = [it for it in front if not (it[0] == 'text' and it[2] == 17.6 and it[1] < -125)]  # keep the LED/console strip clear
    for g in range(4):
        _bracket(front, xs[g * 6] - 5.6, xs[g * 6 + 5] + 5.6, -19.9)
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
    # Hooks: pack order = Gi1/0/1..48 (ordinal 1..48, label order of `rj45`), (chassis only).
    # The NM uplinks (Te1/1/1..8) belong to the C9300-NM-8X module GLB (`slot_nm`), so the chassis emits no NM hooks.
    h = Hooks().run('front', 'rj45', 'eth', 1, rj45, [f'GigabitEthernet1/0/{i + 1}' for i in range(48)], leds='rj45', poe='poe+')
    for x, name, palette in zip((-191.5, -183.5, -175.5, -167.5, -159.5), ('syst', 'actv', 'stck', 'poe', 'bcn'),
                                ('led-green', 'led-green', 'led-green', 'led-green', 'led-blue')):
        h.led('front', f'led_sys_{name}', x, 19.5, 1.9, 1.9, palette=palette)
    h.btn('front', 'btn_mode', -218.5, 17.5, action='mode', travel_mm=.9, latch='momentary', w_mm=4.6, h_mm=4.6)
    return {'prefix': 'c9300', 'skin': 'cisco', 'W': W, 'H': H, 'L': L, 'yc': -20.,
            'rj45': rj45, 'sfpp': sfpp, 'front': front, 'rear': rear, 'top': top, 'hooks': h.items, 'hook_leds': True}


def ccr2116():
    # Offsets measured on the official datasheet front photo (scale_factor 0.2338 mm/px = 443 mm / 1895 px) and rear photo (0.1396 mm/px).
    W, H, L = 443, 44, 199
    sfp = [(-205.3, -10.3), (-205.3, 5.4), (-189.1, -10.3), (-189.1, 5.4)]  # faceplate: 1 and 3 below, 2 and 4 above
    eth = [(-168.6 + c * 16.8 + (c // 4) * 4.0, -7.5) for c in range(12)]  # one row, three groups of four
    front = [('logo', 'mikrotik', 198, 13.6, 4.6), ('text', 176, 7.4, 'CCR2116-12G-4S+', 2.2, 'l', 'ink')]
    silk = []
    _numbers(front, eth, zoff=17.2, slit_w=0)   # one row: numbers 1..12 under their own jack
    _numbers(front, sfp, zoff=15.5, slit_w=0, size=1.5)
    _group(front, silk, 'gigabit-ethernet', eth, 'GIGABIT ETHERNET', side=1, ph=9.0, pad=1.0)
    _group(front, silk, 'sfp+', sfp, side=-1, vertical=True, ph=9.0, pad=1.6)
    front += [('text', 45.4, 13.6, 'CONSOLE', 1.4, 'c', 'ink_dim'), ('text', 45.4, -17.2, 'ETH/BOOT', 1.4, 'c', 'ink_dim'),
              ('text', 60.1, -17.2, 'USB', 1.4, 'c', 'ink_dim'), ('text', 69.2, -17.2, 'MODE', 1.3, 'c', 'ink_dim'),
              ('text', 79.0, -17.2, 'RESET', 1.3, 'c', 'ink_dim')]
    leds = (('user', 3.7, 'led-green', 'USER'), ('fault', -1.2, 'led-amber', 'FAULT'),
            ('pwr2', -6.1, 'led-green', 'PWR 2'), ('pwr1', -11.0, 'led-green', 'PWR 1'))
    for _, z, _, name in leds:
        front.append(('text', 90.5, z, name, 1.2, 'l', 'ink_dim'))
    rear = [('text', -192.7, 19.4, 'PSU1', 1.5, 'c', 'ink'), ('text', -114.4, 19.4, 'PSU2', 1.5, 'c', 'ink')]
    top = [('vents', -205, -90, 55, 90, 6.5, 3.2, 'slot'),
           ('rect', 15, 20, 100, 50, 'sticker'), ('text', 57, 35, 'CCR2116-12G-4S+', 3.0, 'c', 'ink_dark')]
    # Hooks, pack order: ether1..12 (1..12), ether13 mgmt (13), sfp-sfpplus1..4 (14..17), console0 (18). The USB 3.0 port is
    # not a pack interface, so it has no hook.
    h = Hooks().run('front', 'rj45', 'eth', 1, eth, [f'ether{i + 1}' for i in range(12)], leds='rj45', role='data')
    h.port('front', 'rj45', 'eth', 13, 45.4, -9.1, 'ether13', 'rj45', role='mgmt')
    for i, (x, z) in enumerate(sfp):
        h.port('front', 'sfp', 'sfp', 14 + i, x, z, f'sfp-sfpplus{i + 1}', cage='sfp+', role='uplink')
        h.led('front', f'led_p{14 + i:03d}_link', x, z + 5.0, 1.6, .9, port=f'port_{14 + i:03d}', scheme='sfp-1led')
    h.port('front', 'rj45', 'console', 18, 45.4, 5.4, 'console0', role='console')
    for name, z, palette, _ in leds:
        h.led('front', f'led_sys_{name}', 87.0, z, 1.9, 1.9, palette=palette)
    h.btn('front', 'btn_mode', 69.2, -9.0, action='mode', travel_mm=.9, latch='momentary', w_mm=4.4, h_mm=4.4)
    return {'prefix': 'ccr2116', 'skin': 'mikrotik', 'W': W, 'H': H, 'L': L, 'atlas_w': 4096,
            'sfp': sfp, 'eth': eth, 'silk': silk, 'front': front, 'rear': rear, 'top': top, 'hooks': h.items, 'hook_leds': True,
            'rear_psu_x': (-192.7, -114.4), 'fan_x': (0.0, 39.2, 79.2, 119.3)}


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
            'qsfp': q, 'front': front, 'rear': rear, 'top': top, 'anchors': _anchors(('qsfp', q)),
            'rear_frus': {'psu': [-170, -95], 'fan': [-30 + i * 40 for i in range(6)]}, 'psu_wh': (60, 36), 'fan_wh': (34, 36)}


def _grid(count, x0, x1=None, rows=2, z=8.2, pitch=None, gap_every=0, gap=0.0):
    """Port centres, column-major (top then bottom). Either x0..x1 or an explicit pitch; `gap` is added every `gap_every` columns."""
    cols = math.ceil(count / rows)
    pitch = pitch if pitch is not None else (x1 - x0) / max(1, cols - 1)
    return [(x0 + (i // rows) * pitch + (((i // rows) // gap_every) * gap if gap_every else 0), (z, -z)[i % rows])
            for i in range(count)]


def _two_row(xs, z=8.2):
    """Connector centres from measured column positions, upper port before lower for each column."""
    return [(x, row_z) for x in xs for row_z in (z, -z)]


def _rack(prefix, skin, W, H, L, model, groups, logo_x=132, brand=None, strip=False, extras=(), notes=(), bays=()):
    """Compact data-driven SKU used by the R1 rollout builders.
    brand: {'logo': (x, z, h), 'title': (x, z, size, anchor), 'line': (x0, z, x1) | None} overrides the default block;
    strip=True puts a small logo + title in the top strip above a dense two-row port field.
    extras: (kind, x, z, label, label_z) rows for console / mgmt / USB / reset / LED parts (kind 'led-*' for LEDs).
    bays: (kind, x, z, w, h, label) blank NIM / PIM style slot covers."""
    aspect = SKINS[skin]['logo_aspect']
    if strip and brand is None:
        h, lz = 3.8, H / 2 - 3.2
        brand = {'logo': (logo_x, lz, h), 'title': (logo_x + h * aspect + 3, lz, 2.6, 'l'), 'line': None}
    elif brand is None:
        brand = {'logo': (logo_x, min(9.5, H / 2 - 4), 6.0), 'title': (logo_x, -3.5, 3.0, 'l'),
                 'line': (logo_x, -8.5, W / 2 - 8)}
    lx, lz, lh = brand['logo']
    tx, tz, ts, ta = brand['title']
    front = [('logo', skin, lx, lz, lh), ('text', tx, tz, model, ts, ta, 'ink')]
    if brand.get('line'):
        x0, z0, x1 = brand['line']
        front.append(('line', x0, z0, x1, z0, .45, 'accent'))
    ports = {}
    for kind, points, start in groups:
        ports.setdefault(kind, []).extend(points)
        rows = {z for _, z in points}
        # str start = prefix label (S1, X1, ...); list/tuple start = explicit labels
        label = (lambda i, s=start: f'{s}{i + 1}') if isinstance(start, str) else (lambda i, s=start: s[i]) if isinstance(start, (list, tuple)) else None
        if len(rows) > 1:
            zoff = max(abs(z) for z in rows) + 7.5
            _numbers(front, points, start=0 if label else start, size=1.25, zoff=zoff, slit_off=zoff - 1.9,
                     slit_w=3.0 if kind == 'rj45' else 4.2, label=label)
        else:
            front += [('text', x, z - 7.0, label(i) if label else str(start + i), 1.25, 'c', 'ink')
                      for i, (x, z) in enumerate(points)]
    for kind, x, z, label, label_z in extras:
        if label:
            front.append(('text', x, label_z, label, 1.2, 'c', 'ink_dim'))
    for _, x, z, w, h, label in bays:
        front.append(('text', x, z + h / 2 + 2.6, label, 1.4, 'c', 'ink_dim'))
    front += list(notes)
    rear = [('text', -W / 2 + 18, min(15.5, H / 2 - 3), 'FAN / POWER', 1.4, 'l', 'ink_dim')]
    top = [('vents', -W / 2 + 18, -L / 2 + 20, W / 2 - 18, L / 2 - 20, 7, 3.2, 'slot')]
    return {'prefix': prefix, 'skin': skin, 'W': W, 'H': H, 'L': L, 'ports': ports,
            'front': front, 'rear': rear, 'top': top, 'extras': list(extras),
            'bays': [b[:5] for b in bays], 'screws': not strip and H >= 30}


class Hooks:
    """Interaction-hook list for a SKU (naming convention in FIDELITY.md): ports (`port_NNN`, NNN = pack interface
    ordinal) with their link/activity LED quads, buttons (`btn_*`) and system LEDs (`led_sys_*`). Pure data: the
    Blender builder turns each entry into an empty node / LED quad on the front or rear plane."""

    def __init__(self):
        self.items = []

    def port(self, plane, conn, pack_type, ordinal, x, z, ifname, leds=None, **extra):
        """conn = physical connector (rj45, sfp, sfp28, qsfp, usb-a, usb-c, mini-dp, ocp3-slot, sc-apc, rj11);
        pack_type = the pack's `ports[].type`; leds: 'rj45' (link left + act right in the jack's LED windows),
        'sfp' (one link/act LED above the cage) or None."""
        pid = f'{ordinal:03d}'
        self.items.append({'t': 'port', 'name': f'port_{pid}', 'plane': plane, 'x': x, 'z': z,
                           'extras': {'type': conn, 'pack_type': pack_type, 'ordinal': ordinal, 'ifname': ifname, **extra}})
        if leds == 'rj45':
            for sign, kind in ((-1, 'link'), (1, 'act')):
                self.items.append({'t': 'led', 'name': f'led_p{pid}_{kind}', 'plane': plane, 'x': x + sign * 4.0,
                                   'z': z + 3.99, 'w': 1.5, 'h': .9, 'sw': 'led-off',
                                   'extras': {'port': f'port_{pid}', 'scheme': 'rj45-2led'}})
        elif leds == 'sfp':
            self.items.append({'t': 'led', 'name': f'led_p{pid}_link', 'plane': plane, 'x': x, 'z': z + 6.0,
                               'w': 1.6, 'h': .9, 'sw': 'led-off', 'extras': {'port': f'port_{pid}', 'scheme': 'sfp-1led'}})
        return self

    def btn(self, plane, name, x, z, **extra):
        self.items.append({'t': 'btn', 'name': name, 'plane': plane, 'x': x, 'z': z, 'extras': extra})
        return self

    def led(self, plane, name, x, z, w=1.9, h=1.9, sw='led-off', **extra):
        self.items.append({'t': 'led', 'name': name, 'plane': plane, 'x': x, 'z': z, 'w': w, 'h': h, 'sw': sw, 'extras': extra})
        return self

    def run(self, plane, conn, pack_type, start, points, names, leds=None, **extra):
        """Consecutive ports of one kind: ordinals start.., one (x, z) per name."""
        for i, ((x, z), name) in enumerate(zip(points, names)):
            self.port(plane, conn, pack_type, start + i, x, z, name, leds, **extra)
        return self


def _divider(x, h=19.0):
    return ('line', x, -h, x, h, .3, 'ink_dim')


def c8235():
    # Cisco 8200 data-sheet Figure 1 (1043 x 347 px): the 438.2 mm body
    # spans about 955 px => 0.4588 mm/px. The two RJ45 centres are at
    # x=203.5/248.5 px and the two SFP+ cage centres at x=310/376 px.
    rj45 = [(-147.3, 0.0), (-126.6, 0.0)]
    sfpp = [(-98.4, 0.0), (-68.1, 0.0)]
    extras = [('console', -205, 8.2, 'CON', 15.7), ('usb', -189, 8.2, 'USB', 15.7), ('usbc', -174, 8.2, 'USB-C', 15.7),
              ('reset', -162, 8.2, 'RST', 15.7),
              ('led-green', -205, -8.2, 'SYS', -13.6), ('led-green', -197, -8.2, 'ACT', -13.6),
              ('led-off', -189, -8.2, 'ALM', -13.6), ('led-green', -181, -8.2, 'PWR', -13.6)]
    notes = [_divider(-153), ('text', -137, 13.2, '2.5GE', 1.4, 'c', 'ink_dim'), ('text', -83, 13.2, 'SFP+', 1.4, 'c', 'ink_dim')]
    sku = _rack('c8235-e-g2', 'cisco', 438.2, 43.9, 300, 'C8235-E-G2', [
        ('rj45', rj45, 0), ('sfp', sfpp, 0)], 140,
        extras=extras, notes=notes, bays=[('nim', -10, 0, 100, 34, 'NIM 0/1'), ('pim', 80, 0, 56, 34, 'PIM 0/2')])
    h = Hooks().run('front', 'rj45', 'eth', 1, rj45,
                    [f'TwoPointFiveGigE0/0/{i}' for i in range(1, 3)], 'rj45')
    h.run('front', 'sfp', 'sfp', 3, sfpp,
          [f'GigabitEthernet0/0/{i}-sfp' for i in range(1, 3)], 'sfp', cage='sfp+')
    h.led('front', 'led_sys_status', -205, 15.0, 1.8, 1.8, palette='led-green')
    sku['atlas_w'] = 4096
    # Rear (V: internal AC supply and the input of the optional external one are there; the places are not dimensioned: UNVERIFIED).
    return _hooked(sku, h, rear_parts=[('iec', 180, 0), ('rps', 145, 0)], rear=[('vents', -200, -16, 110, 16, 6, 3.0, 'slot'),
                   ('text', 180, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('text', 145, 12.4, 'EXT PSU', 1.3, 'c', 'ink')])


def c9500():
    # Official data-sheet Figure 3 (1800 x 176): chassis 444.5 mm spans about
    # 1759 px => scale_factor 0.2527 mm/px. The sixteen carrier columns run
    # x=247..1722 px; odd/even ordinals occupy the upper/lower cage in each.
    xs = [round((x - 915.0) * (444.5 / 1759), 1) for x in (247, 345, 444, 542, 641, 739, 838, 936, 1035, 1133, 1232, 1330, 1429, 1527, 1626, 1722)]
    qsfp = _two_row(xs)
    extras = [('led-green', -206, -14.4, '', 0), ('led-green', -198, -14.4, '', 0), ('led-off', -190, -14.4, '', 0),
              ('rj45', -177, -14.4, 'MGMT', -20.6), ('console', -162, -14.4, 'CON', -20.6), ('usb', -146, -14.4, 'USB', -20.6)]
    sku = _rack('c9500-32c', 'cisco', 444.5, 43.9, 538.5, 'Catalyst 9500-32C',
                [('qsfp', qsfp, 1)], -207, extras=extras)
    h = Hooks().run('front', 'qsfp', 'qsfp', 1, qsfp,
                    [f'HundredGigE1/0/{i}' for i in range(1, 33)],
                    leds='sfp', cage='qsfp28')
    h.led('front', 'led_sys_status', -180.5, 13.0, 1.8, 1.8, palette='led-green')
    sku['rear_frus'] = {'psu': [(-165.0, 0.0), (-82.0, 0.0)], 'fan': [(95.0, 0.0)]}
    sku['psu_wh'] = (76.0, 34.0)
    sku['fan_wh'] = (170.0, 34.0)
    sku['atlas_w'] = 4096
    return _hooked(sku, h)


def _asr_cards():
    # Official Figure 19 orders slot 5 at the top through slot 0 at the bottom:
    # LC3, LC2, LC1, LC0, RSP1, RSP0. Row pitch is about 40 mm on the
    # 441 mm front; the drawing is not manufacturing CAD.
    return [
        ('lc-blank', 0, 40, 'SLOT 5 / LC3'),
        ('lc-blank', 0, 0, 'SLOT 4 / LC2'),
        ('lc-blank', 0, -40, 'SLOT 3 / LC1'),
        ('lc24', 0, -80, 'SLOT 2 / LC0'),
        ('rsp', 0, -120, 'SLOT 1 / RSP1'),
        ('rsp', 0, -160, 'SLOT 0 / RSP0'),
    ]


def asr9006():
    """10RU modular chassis: two fan trays, four line-card and two RSP slots,
    stacked as Cisco's ASR 9006 slot-ID drawing. LC0 carries the default
    24x10GE card; both RSP5 cards expose two management RJ45 ports."""
    sku = _rack('asr9006', 'cisco', 444.5, 441, 559, 'ASR 9006', [], 0, brand={
        'logo': (-196, -188, 13.0), 'title': (-150, -188, 5.5, 'l'), 'line': (-150, -197, 10)})
    front = sku['front']
    cards = _asr_cards()
    for kind, cx, cz, name in cards:
        front += [('rect', cx - 190, cz - 17, cx + 190, cz + 17, 'card'),
                  ('text', cx, cz, name, 2.0, 'c', 'ink')]
        if kind == 'rsp':
            for i, label in enumerate(('MGMT0', 'MGMT1')):
                front.append(('text', -172 + i * 20, cz + 10, label, 1.1, 'c', 'ink_dim'))
        elif kind == 'lc24':
            front.append(('text', 0, cz + 24, 'A9K-24X10GE-1G-SE', 1.6, 'c', 'ink_dim'))
        else:
            front += [('vents', -175, cz - 11, 175, cz + 11, 8, 2.8, 'slot'), ('text', 0, cz, 'FILLER', 1.5, 'c', 'ink_dim')]
    front += [('vents', -190, 118, -48, 204, 7, 3.0, 'slot'), ('vents', -42, 118, 55, 204, 7, 3.0, 'slot'),
              ('text', -119, 111, 'FAN TRAY A', 1.8, 'c', 'ink_dim'), ('text', 6, 111, 'FAN TRAY B', 1.8, 'c', 'ink_dim'),
              ('text', 100, 155, 'AIR EXHAUST', 1.7, 'c', 'ink_dim')]
    line_ports = [(round(-163 + i * 14.2, 1), -80) for i in range(24)]
    rsp0 = [(-172.0, -160), (-152.0, -160)]
    rsp1 = [(-172.0, -120), (-152.0, -120)]
    h = Hooks().run('front', 'sfp', 'sfp', 1, line_ports,
                    [f'TenGigE0/0/0/{i}' for i in range(24)], 'sfp', cage='sfp+', slot='slot_lc0')
    h.run('front', 'rj45', 'eth', 25, rsp0,
          [f'MgmtEth0/RSP0/CPU0/{i}' for i in range(2)], 'rj45', slot='slot_rsp0')
    h.run('front', 'rj45', 'eth', 27, rsp1,
          [f'MgmtEth0/RSP1/CPU0/{i}' for i in range(2)], 'rj45', slot='slot_rsp1')
    sku['cards'] = cards
    sku['line_ports'] = line_ports
    sku['rsp_ports'] = {'rsp0': rsp0, 'rsp1': rsp1}
    sku['front_anchors'] = (
        [('slot_lc0', 0, -80), ('slot_lc1', 0, -40), ('slot_lc2', 0, 0), ('slot_lc3', 0, 40),
         ('slot_rsp0', 0, -160), ('slot_rsp1', 0, -120)]
        + [(f'psu_bay_{i + 1}', -165.0 + i * 110.0, -198.0) for i in range(4)]
        + [(f'fan_bay_{i + 1}', -119.0 + i * 125.0, 161.0) for i in range(2)]
    )
    sku['bays'] = []
    sku['front_access'] = 'boards, fan trays and power shelf are drawn out at the front (Cisco hardware guide, figure 19)'
    return _hooked(sku, h)


def _qfx_sfp():
    return _grid(48, -211.5, pitch=13.9, gap_every=6, gap=2.5)


def mx204():
    # 1RU, 447 mm body / 19-inch mounting width, 470 deep, 43.7 high (V).
    # Official hardware-guide Figure 42: scale_factor=0.3283 mm/px
    # (482.6 mm / 1470 px). QSFP28s form one row; SFP+ is two rows of four.
    q = [(-165.9, -12.0), (-147.2, -12.0), (-128.5, -12.0), (-110.0, -12.0)]
    sfp = [(x, z) for x in (-88.1, -73.0, -57.6, -42.2) for z in (2.5, -12.0)]
    extras = [('rj45', 23.0, 0.0, 'MGMT', 7.5), ('rj45n', 62.0, 0.0, 'CON', -8.0),
              ('usb', 102.0, 0.0, 'USB', -8.0), ('led-off', 128.0, 0.0, 'ALM', -8.0),
              ('led-green', 136.0, 0.0, 'SYS', -8.0), ('led-green', 144.0, 0.0, 'PWR', -8.0)]
    notes = [_divider(-99), ('text', -138.0, 17.0, 'QSFP28', 1.4, 'c', 'ink_dim'),
             ('text', -65.1, 17.0, 'SFP+', 1.4, 'c', 'ink_dim')]
    sku = _rack('mx204', 'juniper', 447, 43.7, 470, 'MX204', [
        ('qsfp', q, 0), ('sfp', sfp, 0)], -220,
        extras=extras, notes=notes) | {
        'rear_frus': {'psu': [113, 150], 'fan': [-116, -71, -23]},
        'psu_wh': (40, 35), 'fan_wh': (40, 38), 'bay_depth': 10}
    h = Hooks().run('front', 'qsfp', 'qsfp', 1, q, [f'et-0/0/{i}' for i in range(1, 5)], 'sfp', cage='qsfp28')
    h.run('front', 'sfp', 'sfp', 5, sfp, [f'xe-0/1/{i}' for i in range(1, 9)], 'sfp', cage='sfp+')
    return _hooked(sku, h)


def qfx5120():
    # 1U 440.9 x 43.7 x 520.2 (V). 48 x SFP28 + 8 x QSFP28 (pack ordinals 0..55, et-0/0/N); rear (V, Juniper chassis page): 2 PSU bays
    # and 5 fan modules. PSU/fan module sizes are unpublished, so only bay anchors are emitted; rear x/z authored.
    sku = _rack('qfx5120-48y', 'juniper', 441, 43.7, 520, 'QFX5120-48Y', [
        ('sfp28', _qfx_sfp(), 0), ('qsfp', _grid(8, 148, pitch=19.4), 48)], 70, strip=True)
    h = Hooks()
    h.run('front', 'sfp28', 'sfp28', 1, sku['ports']['sfp28'], [f'et-0/0/{i}' for i in range(48)], leds='sfp')
    h.run('front', 'qsfp', 'qsfp', 49, sku['ports']['qsfp'], [f'et-0/0/{i}' for i in range(48, 56)], leds='sfp')
    rear = [('text', x, 19.4, f'PSU {i}', 1.3, 'c', 'ink') for i, x in enumerate((-176, -102))] + \
           [('text', -35 + 46 * i, 19.4, f'FAN {i}', 1.3, 'c', 'ink') for i in range(5)]
    return _hooked(sku, h, rear=rear, rear_frus={'psu': [-176, -102], 'fan': [-35 + 46 * i for i in range(5)]}, fan_wh=(40, 34), bay_depth=14)


def ccr2004():
    # Pack: ether1 + 12 SFP+ + 2 SFP28; the second RJ45 is the serial console. Offsets measured on the official datasheet front
    # photo (scale_factor 0.1629 mm/px = 443 mm / 2719 px). Faceplate: SFP28 1 below / 2 above (printed 1v 2^), MGMT/BOOT below CONSOLE.
    # LEDs stay baked: the pack lists no LED inventory (UNVERIFIED), so no led_sys_* hooks.
    extras = [('console', 63.7, 3.3, 'CON', 14.0), ('reset', 76.2, -9.6, '', 0),
              ('led-green', 84.1, 3.3, '', 0), ('led-off', 84.1, -1.2, '', 0), ('led-off', 84.1, -5.8, '', 0), ('led-off', 84.1, -10.3, '', 0)]
    sku = _rack('ccr2004', 'mikrotik', 443, 44, 224, 'CCR2004-1G-12S+2XS', [
        ('sfp', _grid(12, -178.9, pitch=19.65, rows=1, z=-9.8), 1), ('sfp28', [(-199.9, -9.6), (-199.9, 5.1)], 13),
        ('rj45', [(63.7, -9.6)], 1)], 70, extras=extras)
    sku['atlas_w'] = 4096
    sku['rear_parts'] = [('iec', 180, 0), ('iec', 140, 0)]  # two AC inputs (V); their places are UNVERIFIED
    # Hooks, pack order: ether1 (1), sfp-sfpplus1..12 (2..13), sfp28-1..2 (14..15); the second RJ45 is the serial console (no pack port).
    # Rear: PSU module size, hot-swap and fans are unpublished, so no rear anchors or fan outlets are emitted.
    h = Hooks().port('front', 'rj45', 'eth', 1, *sku['ports']['rj45'][0], 'ether1', 'rj45')
    h.run('front', 'sfp', 'sfp', 2, sku['ports']['sfp'], [f'sfp-sfpplus{i + 1}' for i in range(12)], leds='sfp', cage='sfp+')
    h.run('front', 'sfp28', 'sfp28', 14, sku['ports']['sfp28'], ['sfp28-1', 'sfp28-2'], leds='sfp')
    return _hooked(sku, h)


def crs326():
    # Measured on the official brochure photos (CRS326-24Splus2QplusRM_250749.pdf p.1, front 2879x746 px, rear 2782x726 px).
    # Front scale 0.17575 mm/px = 482.6 mm (19-inch ear width, derived; the cage pitch 14.0 mm clears the 13.55 mm SFF-8432 body, the
    # 443 mm V body width is not visible in the flat front photo). Rear scale 0.1666 mm/px = 443 mm (V) over the rear panel.
    # Faceplate: odd SFP+ on the bottom row, even on top; QSFP+ 1 below / 2 above; CONSOLE above MGMT/BOOT (printed).
    S, xc = 0.17575, 1445
    top = [315.5, 396.5, 478.5, 559.5, 674.5, 756.5, 838, 919.5, 1035.5, 1117, 1198.5, 1280]
    bot = [318.5, 399.5, 481.5, 562.5, 677.5, 759, 840.5, 921.5, 1038.5, 1120, 1201.5, 1283]
    zt, zb = 6.4, -9.0
    sfp = [(round(((bot if n % 2 == 0 else top)[n // 2] - xc) * S, 1), zb if n % 2 == 0 else zt) for n in range(24)]
    qsfp = [(-4.7, zb), (-4.7, zt)]
    extras = [('console', 19.7, 6.0, '', 0), ('rj45n', 19.7, -10.2, '', 0), ('usb', 41.8, -3.9, '', 0), ('reset', 33.2, -10.2, '', 0)]
    sku = _rack('crs326-24s-2q', 'mikrotik', 443, 44, 200, 'CRS326-24S+2Q+RM', [('sfp', sfp, 1), ('qsfp', qsfp, 25)], 100,
                brand={'logo': (198, 13.6, 4.6), 'title': (176, 7.4, 2.2, 'l'), 'line': None}, extras=extras)
    sku['front'] += [('text', 19.7, 15.5, 'CONSOLE', 1.3, 'c', 'ink_dim'), ('text', 19.7, -17.6, 'MGMT/BOOT', 1.3, 'c', 'ink_dim'),
                     ('text', 33.2, -17.6, 'RESET', 1.2, 'c', 'ink_dim')]
    for name, z in (('USER', 4.0), ('FAULT', -.9), ('PWR 2', -5.8), ('PWR 1', -10.5)):
        sku['front'].append(('text', 54.0, z, name, 1.2, 'l', 'ink_dim'))
    # Hooks, pack order: sfp-sfpplus1..24 (1..24), qsfpplus1..2 (25..26); MGMT/BOOT, console and USB are not pack interfaces.
    h = Hooks().run('front', 'sfp', 'sfp', 1, sfp, [f'sfp-sfpplus{i + 1}' for i in range(24)], leds='sfp', cage='sfp+')
    h.run('front', 'qsfp', 'qsfp', 25, qsfp, ['qsfpplus1', 'qsfpplus2'], leds='sfp')
    for name, z, palette in (('user', 4.0, 'led-green'), ('fault', -.9, 'led-red'), ('pwr2', -5.8, 'led-blue'), ('pwr1', -10.5, 'led-blue')):
        h.led('front', f'led_sys_{name}', 51.1, z, 1.9, 1.9, palette=palette)
    psu_x = (-194.9, -109.1)
    sku['rear'] = [('text', x, 12.0, f'POWER {i + 1}', 1.3, 'c', 'ink_dim') for i, x in enumerate(psu_x)]
    return _hooked(sku, h, rear_parts=[('iec', x, -4.2) for x in psu_x] + [('fan', x, -1.7) for x in (4.2, 52.3, 114.9)],
                   fan_wh=(36, 36), fan_r=16, rear_anchors=[(f'psu_bay_{i + 1}', x, -4.2) for i, x in enumerate(psu_x)])


def rb5009():
    # 220 x 22 x 125 mm body (V datasheet). The official front photo has reset/DC,
    # SFP+, USB, then two four-port RJ45 banks with a wider gap before Ethernet 5.
    # scale_factor=0.2052 mm/px (220 mm across the 1072 px body front).
    frus = [(-39.6, 0), (-27.3, 0), (-14.4, 0), (-1.8, 0),
            (30.6, 0), (43.2, 0), (56.1, 0), (68.6, 0)]
    brand = {'logo': (-104, 8.0, 4.6), 'title': (104, 7.2, 2.6, 'r'), 'line': None}
    extras = [('led-green', -101, 3.4, '', 0), ('led-off', -101, -3.4, '', 0)]
    sku = _rack('rb5009', 'mikrotik', 220, 22, 125, 'RB5009UG+S+IN', [
        ('sfp', [(-72.1, 0)], 1), ('rj45', frus, 1)], brand=brand, extras=extras)
    sku['top'] = []  # its slots are modelled
    h = Hooks().run('front', 'sfp', 'sfp', 1, sku['ports']['sfp'], ['sfp-sfpplus1'], leds='sfp', cage='sfp+')
    h.run('front', 'rj45', 'eth', 2, sku['ports']['rj45'], [f'ether{i}' for i in range(1, 9)], leds='rj45')
    return _hooked(sku, h)


def hex_rb750():
    # 113 x 89 x 28 mm (V datasheet). Official front photo:
    # scale_factor=0.0431 mm/px (113 mm over the 2622 px front-panel width).
    # The RJ45 row is deliberately right-aligned beside the power/reset/USB
    # control block; its left edge is not the chassis centre.
    eth = [(-13.1, -0.5), (0.9, -0.5), (14.9, -0.5), (29.0, -0.5), (43.0, -0.5)]
    brand = {'logo': (-52, 10.2, 4.4), 'title': (52, 10.2, 3.0, 'r'), 'line': None}
    extras = [('usb', -25.8, -0.7, 'USB', 4.8), ('led-green', -37.4, -0.5, 'PWR', -5.2)]
    # The hook LED quads stand 0.12 mm proud of the front skin, so recess the
    # physical shell by that amount; the assembled bbox remains exactly 89 mm.
    sku = _rack('hex-rb750gr3', 'mikrotik', 113, 28, 88.88, 'hEX', [
        ('rj45', eth, 1)], brand=brand, extras=extras)
    h = Hooks().run('front', 'rj45', 'eth', 1, eth, [f'ether{i}' for i in range(1, 6)], leds='rj45')
    return _hooked(sku, h)


def _dome(height, edge, crown=.30, full=.75, back=.93, power=2, steps=14):
    """Profile of a ceiling access point (`ap_profile`): a shallow base that widens up to the seam `edge` mm above the back, and a dome from there.
    `full`: 1 is a quarter ellipse, 0 a parabola; `power`: above 2 the top is flatter and the shoulder rounder."""
    def drop(f):
        return full * (1 - math.sqrt(1 - f ** power)) + (1 - full) * f ** power
    span = drop(crown)
    dome = []
    for i in range(steps + 1):
        f = math.sin(math.pi / 2 * (1 - i / steps))  # close together at the edge, where it turns
        f = crown + (1 - crown) * f
        dome.append((f, height - (height - edge) * (drop(f) - span) / (1 - span)))
    return [[(back, 0), (back + (1 - back) * .35, 1.2), (.992, edge - .6)], [(.992, edge - .6), (.992, edge)], [(1, edge), *dome[1:], (crown - .01, height)]]


def _ap(prefix, skin, W, H, L, model, ports, brand, extras=(), notes=(), chamfer=12.0, vents=()):
    sku = _rack(prefix, skin, W, H, L, model, [('rj45', ports, 0)] if ports else [], brand=brand, extras=extras, notes=notes)
    sku['front'] += list(vents)
    sku['ap'], sku['chamfer'], sku['rear'] = True, chamfer, []  # the logo recess looks straight into the rear plate
    return sku


def c9166():
    # Official underside image 357831.jpg (857 x 600): the 241.3 mm body
    # spans 822 px => scale_factor 0.2936 mm/px. The 5GbE RJ45 is 9.4 mm
    # left of the body centre and 7 mm below it, the console right of it, the reset pinhole left.
    brand = {'logo': (-100, 12.0, 6.5), 'title': (-100, 1.0, 3.6, 'l'), 'line': None}
    return _ap('c9166', 'cisco-ap', 241.3, 56.9, 241.3, 'Catalyst 9166', [(-9.4, -7.0)], brand, chamfer=26.0) | {
        # data sheet picture: sides that are never straight, the seam a third up, a slit for the status LED between the mark and the front edge
        'squircle': 4.0, 'ap_profile': _dome(56.9, 19, crown=.45, full=.9, back=.90, power=5), 'ap_marks': [(0, -62, 3, 10, 'led-green')],
        'round_logo': (0, 8, 60, 30), 'top': [],
        'port_panel_y': -7.0, 'underside': (('reset', -32.0), ('console', 13.0), ('dc', 28.5))}  # where the DC jack lies in the row is UNVERIFIED


def cap_ax():
    # Official underside photo (2249_hi_res.png, 2500 x 2500): the 228 mm circular
    # rim projects to a 4449.22 px major axis (scale_factor=0.05124 mm/px); the
    # two RJ45 centres are x=1086.5/1441.5 px about rim centre x=1258.77 px.
    # The connector row is 42.2 mm from the rim centre after correcting the
    # measured perspective foreshortening.
    sku = _ap('cap-ax', 'mikrotik', 228, 48, 228, 'cAP ax', [(-8.8, -10), (9.4, -10)],
              {'logo': (-35, 20, 6), 'title': (-35, 20, 1, 'l'), 'line': None}) | {
                  # product pictures 2247/2248: a rim round a bowl, about 42 openings between ribs (counted), a flat disc of 3/4 of the width in the
                  # middle with a ring of 19 mm and no lettering; 2249: reset and DC right of the sockets. How deep the disc lies is UNVERIFIED.
                  'round': True, 'port_panel_y': -42.2, 'no_mark': True, 'top': [], 'underside': ('reset', 'dc'),
                  'ap_profile': [[(.94, 0), (.955, 2), (.985, 16), (1, 34), (1, 44), (.997, 46.6), (.985, 48), (.970, 47.6)], [(.970, 47.6), (.86, 42.5), (.765, 39)], [(.765, 39), (.755, 39)]],
                  'ap_slots': [(42, .955, .80, 3.0, 'cavity')], 'ap_rings': [(.083, 1.1, 'ear-edge')]}
    h = Hooks()
    h.port('top', 'radio', 'wifi', 1, 0, 0, 'radio-2g4', virtual=True)
    h.port('top', 'radio', 'wifi', 2, 0, 0, 'radio-5g', virtual=True)
    h.port('bottom', 'rj45', 'eth', 3, -8.8, -10, 'eth0', 'rj45')
    h.port('bottom', 'rj45', 'eth', 4, 9.4, -10, 'eth1', 'rj45')
    return _hooked(sku, h)


def ltap():
    # Official kit sheet front view at 300 dpi: the 170 mm body spans 1556 px
    # (scale_factor=0.10925 mm/px), placing ETH1 15.8 mm left of centre and
    # 7.3 mm below the front-face centre. LTE/WLAN are internal radios, not
    # external connectors, so their anchors are explicitly virtual.
    brand = {'logo': (26, 9.0, 6.0), 'title': (32, -3.5, 3.2, 'l'), 'line': (32, -8.5, 77)}
    extras = [('usb', -38.0, -7.3, 'USB', -14.0),
              ('sim', 21.5, 3.0, '', 0), ('sim', 21.5, -1.0, '', 0), ('sim', 21.5, -5.0, '', 0),
              ('reset', -48.5, -4.0, '', 0),
              ('led-green', -39.0, 6.0, 'PWR', 4.8), ('led-off', -32.0, 6.0, 'USER', 4.8),
              ('led-off', -25.0, 6.0, 'LTE', 4.8)]
    sku = _ap('ltap-lte7', 'mikrotik', 170, 40, 162, 'LtAP LTE7', [(-15.8, -7.3)], brand, extras, chamfer=5.0)
    h = Hooks()
    h.port('top', 'radio', 'wifi', 1, 0, 0, 'lte1', virtual=True)
    h.port('top', 'radio', 'wifi', 2, 0, 0, 'wlan1', virtual=True)
    h.port('front', 'rj45', 'eth', 3, -15.8, -7.3, 'ether1', 'rj45')
    return _hooked(sku, h)


def _modular_shelf(prefix, skin, W, H, L, model, slots, service_start=1, rear_frus=None):
    gap, margin = 3.0, 18.0
    slot_w = (W - 2 * margin - gap * (slots - 1)) / slots
    bays = [('card', -W / 2 + margin + slot_w / 2 + i * (slot_w + gap), -4,
             slot_w, H - 34, f'{service_start + i}') for i in range(slots)]
    sku = _rack(prefix, skin, W, H, L, model, [], logo_x=-W / 2 + 18,
                brand={'logo': (-W / 2 + 16, H / 2 - 11, 6),
                       'title': (-W / 2 + 42, H / 2 - 11, 3.0, 'l'), 'line': None}, bays=bays)
    sku['rear_frus'] = rear_frus or {}
    return sku


def _olt_shelf(prefix, skin, W, H, L, model, slot_ids, slot_width, rear_frus=None, module_base=None):
    """Modular OLT shell with removable front boards in declared vendor order."""
    sku = _modular_shelf(prefix, skin, W, H, L, model, 1, rear_frus=rear_frus)
    sku['bays'] = []
    gap = 3.0
    start = -(len(slot_ids) * slot_width + (len(slot_ids) - 1) * gap) / 2 + slot_width / 2
    sku['module_slots'] = [
        (slot_id, start + i * (slot_width + gap), -4, slot_width, H - 34)
        for i, slot_id in enumerate(slot_ids)
    ]
    sku['module_base'] = module_base or (slot_width, H - 34)
    return sku


def huawei_bbu5900():
    # 2U. Slots 0-7 half width in four rows, FANf in slot 16 at the left, UPEUe in slots 18 and 19 at the right: a technician's overview of the
    # BBU5900 (telecomhall.net thread 36833, UNVERIFIED), the boards themselves are on Huawei's DBS5900 page. Pack: 12 CPRI on two UBBP, 4
    # backhaul SFP on two UMPT. RC4 round 4: colour unverified, so matte dark grey.
    H = 86
    row = (30.0, 10.0, -10.0, -30.0)
    half = [('card', x, z, 152, 18.6, '') for z in row for x in (-92, 64)]
    bays = [*half[:2], *half[6:], *half[2:6], ('card', -190, 0, 40, 78, ''), ('card', 177, 20, 64, 38, ''), ('card', 177, -20, 64, 38, '')]
    sku = _rack('huawei-bbu5900', 'huawei-dark', 442, H, 310, 'BBU5900', [], bays=bays,
                brand={'logo': (-30, H / 2 - 1.8, 1.8), 'title': (10, H / 2 - 1.8, 1.5, 'l'), 'line': None})
    port = [('sfp', 6)]
    main = [('sfp', 2), ('rj45', 2), ('usb', 1)]
    sku['bay_faces'] = [(0, 'UBBP', port), (1, 'UBBP', port), (2, 'UMPT', main), (3, 'UMPT', main), (8, 'FANf', [('fan', 1)]),
                        (9, 'UPEUe', [('dc', 2)]), (10, 'UPEUe', [('dc', 2)])]
    sku['front_access'] = 'fan unit, power boards and all connectors are on the front'
    return sku


def huawei_ma5800_x7():
    # Official MA5800-X7 front image (848 x 450): 1.30 mm/px from the
    # 442 mm body. Slot 0 is one row, service slots 1-7 are seven stacked
    # rows, then control slots 8-9 are the two bottom rows.
    slots = [('gpio', 0, 101, 342, 22)]
    slots += [(f'svc{i}', 0, 70 - 24 * (i - 1), 342, 22) for i in range(1, 8)]
    slots += [('ctl1', 0, -98, 342, 22), ('ctl2', 0, -120, 342, 22)]
    gpon = [(round(-141.0 + 18.8 * i, 1), 70.0) for i in range(16)]
    xgs = [(round(-126.0 + 36.0 * i, 1), 46.0) for i in range(8)]
    ctl1 = [(round(-119 + 20.0 * i, 1), -98.0) for i in range(4)]
    ctl2 = [(round(-119 + 20.0 * i, 1), -120.0) for i in range(4)]
    h = Hooks().run('front', 'sfp', 'gpon', 1, gpon,
                    [f'gpon0/1/{i}' for i in range(0, 16)], 'sfp', slot='slot_svc1', cage='sfp')
    h.run('front', 'sfp', 'gpon', 17, xgs,
          [f'xgs0/2/{i}' for i in range(0, 8)], 'sfp', slot='slot_svc2', cage='sfp+')
    h.run('front', 'sfp', 'sfp', 25, ctl1,
          [f'10ge0/8/{i}' for i in range(0, 4)], 'sfp', slot='slot_ctl1', cage='sfp+')
    h.run('front', 'sfp', 'sfp', 29, ctl2,
          [f'10ge0/9/{i}' for i in range(0, 4)], 'sfp', slot='slot_ctl2', cage='sfp+')
    sku = _rack('huawei-ma5800-x7', 'huawei', 442, 263.9, 268.7, 'MA5800-X7', [], 0, brand={
        'logo': (-190, 101, 5.5), 'title': (-158, 101, 3.2, 'l'), 'line': None})
    sku['module_slots'] = slots
    sku['module_base'] = (342, 22)
    sku['port_draws'] = ([('sfp', x, z) for x, z in gpon + xgs + ctl1 + ctl2])
    sku['rear_frus'] = {'psu': [(-80, 0), (80, 0)], 'fan': [(0, 0)]}
    sku['psu_wh'] = (48, 34)
    sku['fan_wh'] = (90, 34)
    sku['bay_depth'] = 10
    return _hooked(sku, h)


def huawei_ma5800_x2():
    # Official MA5800-X2 front image: control slots 3-4 are side by side on
    # the upper row; service slots 1-2 are two stacked lower rows. The
    # service boards use the same H901GPHF/H901TWED face geometry as X7,
    # while this compact chassis has a different 2U slot arrangement.
    slots = [('ctl1', -91, 24, 154, 24), ('ctl2', 69, 24, 154, 24),
             ('svc1', -20, -7, 390, 22), ('svc2', -20, -33, 390, 22)]
    gpon = [(round(-141.0 + 18.8 * i, 1), -7.0) for i in range(16)]
    xgs = [(round(-144.0 + 41.1 * i, 1), -33.0) for i in range(8)]
    ctl1 = [(round(-145 + 24.0 * i, 1), 24.0) for i in range(4)]
    ctl2 = [(round(15 + 24.0 * i, 1), 24.0) for i in range(4)]
    h = Hooks().run('front', 'sfp', 'gpon', 1, gpon,
                    [f'gpon0/1/{i}' for i in range(0, 16)], 'sfp', slot='slot_svc1', cage='sfp')
    h.run('front', 'sfp', 'gpon', 17, xgs,
          [f'xgs0/2/{i}' for i in range(0, 8)], 'sfp', slot='slot_svc2', cage='sfp+')
    h.run('front', 'sfp', 'sfp', 25, ctl1,
          [f'10ge0/3/{i}' for i in range(0, 4)], 'sfp', slot='slot_ctl1', cage='sfp+')
    h.run('front', 'sfp', 'sfp', 29, ctl2,
          [f'10ge0/4/{i}' for i in range(0, 4)], 'sfp', slot='slot_ctl2', cage='sfp+')
    sku = _rack('huawei-ma5800-x2', 'huawei', 442, 88.1, 268.7, 'MA5800-X2', [], 0, brand={
        'logo': (-198, 24, 4.4), 'title': (-174, 24, 2.8, 'l'), 'line': None})
    sku['module_slots'] = slots
    sku['module_base'] = (342, 22)
    sku['module_bases'] = {'ctl1': (154, 24), 'ctl2': (154, 24)}
    sku['port_draws'] = ([('sfp', x, z) for x, z in gpon + xgs + ctl1 + ctl2])
    sku['rear_frus'] = {'psu': [(0, 0)], 'fan': [(86, 0)]}
    sku['psu_wh'] = (48, 34)
    sku['fan_wh'] = (70, 34)
    sku['bay_depth'] = 10
    sku['atlas_w'] = 4096
    return _hooked(sku, h)


def huawei_ne40e():
    sku = _modular_shelf('huawei-ne40e-m2k', 'huawei', 442, 88.1, 220, 'NE40E-M2K', 2,
                         rear_frus={'psu': [-80, 80]})
    sku['rear_vents'] = [(-205, -34, 205, 34, 7, 3.2, 'slot')]
    sku['ports'] = {'qsfp': _grid(4, -170, pitch=20, rows=2), 'sfp': _grid(12, -92, pitch=14.0) + _grid(12, 24, pitch=14.0)}  # six columns on either side of the divider
    return sku


def huawei_s5735():
    # Exact-SKU datasheet image hw-001.jpg (383 x 63): 442 mm body spans
    # about 359 px => 1.231 mm/px. Four RJ45 banks of six columns and one
    # 2x2 SFP bank are visible; odd/even rows follow Huawei's numbering rule.
    cols = (15, 27, 39, 51, 63, 75, 92, 104, 117, 129, 141, 153,
            170, 182, 194, 206, 218, 230, 248, 260, 272, 284, 296, 308)
    # the 442/359 scale put column 1 at x=-215.5, its jack past the -221 mm panel edge (plate stayed closed over ports 1-2):
    # squeeze the RJ45 banks 2 % so column 1 sits at -208 and column 24 stays at +145.3 (measured pitch +-1 mm)
    xs = [round(-208.0 + (x - 15) * (145.3 + 208.0) / (308 - 15), 1) for x in cols]
    rj45 = _two_row(xs)
    sfp = _two_row([round((x - 190.0) * (442 / 359), 1) for x in (326, 343)])
    extras = [('console', 202, -8, 'CON', -15), ('led-green', 209, 8, 'SYS', 3),
              ('led-off', 209, -8, 'MST', -15),
              ('button', 199, 9, 'MODE', 3), ('button', 215.5, -4, 'PNP', -10)]  # both on the data sheet; places UNVERIFIED
    # The fixed rear inlet ring projects 0.12 mm beyond the panel plane; use a
    # 219.88 mm source shell so the assembled GLB preserves the published 220 mm.
    sku = _rack('huawei-s5735', 'huawei', 442, 43.6, 219.88, 'CloudEngine S5735-L48T4S-A-V2', [
        ('rj45', rj45, 1), ('sfp', sfp, 49)], 0,
        strip=True, extras=extras)
    h = Hooks().run('front', 'rj45', 'eth', 1, rj45,
                    [f'GigabitEthernet1/0/{i}' for i in range(1, 49)], 'rj45')
    h.run('front', 'sfp', 'sfp', 49, sfp,
          [f'GigabitEthernet1/0/{i}' for i in range(49, 53)], 'sfp', cage='sfp')
    sku['atlas_w'] = 4096
    # rear inlet at the right and a ground screw (V, product page); offsets UNVERIFIED
    return _hooked(sku, h, rear_parts=[('iec', 175, 0), ('ground', 205, 0)], rear=[('text', 175, 12.4, 'AC IN', 1.5, 'c', 'ink')])


def huawei_eg8145():
    # Desktop ONT 195 x 35 x 125 (V). Pack (V, port_inventory): GPON, 4 x GE, Wi-Fi, 1 x POTS, 1 x USB; LEDs Power, PON, LOS, LAN,
    # TEL, USB, WLAN, WPS. LEDs on the front plate; connectors on the rear plate (mm authored, order = pack ordinals).
    leds = _led_row(-84, -5, ('PWR', 'PON', 'LOS', 'LAN', 'TEL', 'USB', 'WLAN', 'WPS'), -12.5, pitch=14, lit=2)
    sku = _r5b_desktop('huawei-eg8145x6', 'huawei', 195, 35, 125, 'OptiXstar EG8145X6-10', [], leds, chamfer=5.0)
    lan = _grid(4, -44, pitch=20, rows=1, z=-3)
    h = Hooks().port('rear', 'sc-apc', 'gpon', 1, -76, -3, 'pon0', role='uplink')
    h.run('rear', 'rj45', 'eth', 2, lan, [f'lan{i}' for i in range(1, 5)], leds='rj45')
    h.port('top', 'radio', 'wifi', 6, 0, 0, 'wlan1', virtual=True, bands='2.4+5GHz')
    h.port('rear', 'rj11', 'voice', 7, 44, -3, 'fxs0', role='pots').port('rear', 'usb-a', 'usb', 8, 68, -3, 'usb0', role='aux')
    return _hooked(sku, h, rear_ports={'sc': [(-76, -3)], 'rj45': lan, 'voice': [(44, -3)]},
                   rear_parts=[('usb', 68, -3), ('dc', 90, -3)],
                   rear=[('text', -76, 5, 'OPTICAL', 1.2, 'c', 'ink'), ('text', -14, 5, 'LAN1-4', 1.2, 'c', 'ink'),
                         ('text', 44, 5, 'TEL', 1.2, 'c', 'ink'), ('text', 68, 5, 'USB', 1.2, 'c', 'ink'), ('text', 90, 5, 'DC IN', 1.2, 'c', 'ink')])


def nokia_lightspan_fx16():
    return _olt_shelf(
        'nokia-lightspan-fx16', 'nokia', 497.4, 622.5, 280, 'Lightspan FX-16',
        tuple(f'lt{i}' for i in range(1, 17)) + ('nta', 'ntb'), 23,
        rear_frus={'fan': [0]},
    ) | {'ears': False, 'rear_parts': [('studs', x, -285) for x in (-60, 60)],  # -48/-60 V branches A and B (V), two-hole lugs (7360 ISAM FX manual); places UNVERIFIED
         'rear_vents': [(-230, -265, 230, 280, 7, 3.2, 'slot')]}


def dzs_velocity_v14():
    """V-CHASSIS-V14: exact 441 x 622 x 280 mm envelope and 18-slot inventory.

    The current DZS datasheet verifies slot counts but not faceplate offsets;
    the band proportions and slot ordering below are authored from the official
    front product image and intentionally remain visual-only cues.
    """
    W, H, L = 441, 622, 280
    slot_ids = ('mgmt1', 'mgmt2') + tuple(f'svc{i}' for i in range(1, 8)) + ('fabric-a', 'fabric-b') + tuple(f'svc{i}' for i in range(8, 15))
    gap, slot_w, slot_h, slot_z = 2.4, 19.0, 390.0, 17.0
    start = -(len(slot_ids) * slot_w + (len(slot_ids) - 1) * gap) / 2 + slot_w / 2
    brand = {'logo': (-194, 286, 8.5), 'title': (-166, 286, 4.2, 'l'), 'line': None}
    sku = _rack('dzs-velocity-v14', 'dzs', W, H, L, 'Velocity V14', [], brand=brand)
    sku['module_slots'] = [
        (slot_id, start + index * (slot_w + gap), -4, slot_w, slot_h)
        for index, slot_id in enumerate(slot_ids)
    ]
    # A representative population makes the tall shelf legible without
    # asserting module SKUs that DZS does not publish in this ordering table.
    # svc1 and fabric-a use the pack's explicitly UNVERIFIED port population;
    # every other face remains a detailed filler/management visual cue.
    card_faces = {slot_id: (slot_id.upper(), []) for slot_id in slot_ids}
    card_faces['mgmt1'] = ('MGMT 1', [('rj45', 2), ('led', 3)])
    card_faces['mgmt2'] = ('MGMT 2', [('rj45', 2), ('led', 3)])
    card_faces['svc1'] = ('ACCESS 1', [('lc', 16), ('led', 2)])
    card_faces['fabric-a'] = ('FABRIC A', [('qsfp', 2), ('lc', 6), ('rj45', 2), ('led', 2)])
    sku['card_faces'] = card_faces
    sku['front'] += [
        ('vents', -202, 225, 202, 272, 6.4, 3.0, 'hex'),
        ('text', -193, 216, 'FAN / AIR INLET', 1.8, 'l', 'ink_dim'),
        ('line', -205, 205, 205, 205, .6, 'accent'),
        ('text', 0, -218, '1   2   3   4   5   6   7        A   B        8   9   10   11   12   13   14', 1.35, 'c', 'ink_dim'),
        ('line', -205, -229, 205, -229, .6, 'accent'),
        ('vents', -205, -294, 205, -242, 6.2, 3.0, 'hex'),
        ('text', -193, -237, 'CABLE MANAGEMENT / FILTER', 1.8, 'l', 'ink_dim'),
    ]
    sku['rear'] = [('text', -202, 292, 'V-CHASSIS-V14', 1.8, 'l', 'ink_dim')]
    sku['rear_parts'] = [('term', x, -285, 2) for x in (-60, 60)]  # dual DC feeds (V); places UNVERIFIED
    sku['rear_vents'] = [(-205, -265, 205, 280, 7, 3.2, 'slot')]
    sku['module_base'] = (slot_w, slot_h)
    sku['screws'] = False
    return sku


def iskratel_lumia_t14():
    """Current Lumia T14 public model: 482.6 x 578 x 290 mm envelope.

    Kontron's February 2026 overview verifies the envelope, 14 slots and the
    12+2 / 13+1 subscriber-to-central layouts.  This authored face follows the
    current manufacturer image in its duplicated-central, fully populated
    presentation; exact millimetre offsets are visual cues, not CAD data.
    """
    W, H, L = 482.6, 578, 290
    slot_ids = tuple(f'svc{i}' for i in range(1, 7)) + ('central-a', 'central-b-or-svc7') + tuple(f'svc{i}' for i in range(8, 14))
    gap, slot_w, slot_h, slot_z = 3.0, 24.0, 430.0, 47.0
    start = -(len(slot_ids) * slot_w + (len(slot_ids) - 1) * gap) / 2 + slot_w / 2
    brand = {'logo': (-189, -247, 7.0), 'title': (-151, -247, 3.4, 'l'), 'line': (-207, -261, 207)}
    sku = _rack('iskratel-lumia-t14', 'iskratel', W, H, L, 'Lumia T14', [], brand=brand)
    sku['module_slots'] = [
        (slot_id, start + index * (slot_w + gap), slot_z, slot_w, slot_h)
        for index, slot_id in enumerate(slot_ids)
    ]
    card_faces = {slot_id: (slot_id.upper(), [('lc', 16), ('led', 2)]) for slot_id in slot_ids if slot_id.startswith('svc')}
    card_faces['central-a'] = ('P300T A', [('rj45', 4), ('qsfp', 2), ('lc', 4), ('led', 3)])
    card_faces['central-b-or-svc7'] = ('P300T B', [('rj45', 4), ('qsfp', 2), ('lc', 4), ('led', 3)])
    sku['card_faces'] = card_faces
    sku['card_face_swatch'] = 'ear-silver'
    sku['card_face_swatches'] = {'central-a': 'pull-green', 'central-b-or-svc7': 'pull-green'}
    sku['card_handle_swatch'] = 'pull-green'
    sku['front'] += [
        ('text', 0, -184, '1   2   3   4   5   6      7   8      9   10   11   12   13   14', 1.45, 'c', 'ink_dim'),
        ('line', -211, -197, 211, -197, .65, 'accent'),
        ('vents', -211, -227, 211, -206, 7.0, 3.2, 'slot'),
        ('text', 190, -272, '13U / 14 SLOT', 1.55, 'r', 'ink_dim'),
    ]
    sku['rear'] = [('text', -218, 270, 'LUMIA T14', 1.8, 'l', 'ink_dim')]
    sku['rear_parts'] = [('term', x, -265, 2) for x in (-60, 60)]  # dual DC feeds (V); places UNVERIFIED
    sku['rear_vents'] = [(-225, -245, 225, 258, 7, 3.2, 'slot')]
    sku['module_base'] = (slot_w, slot_h)
    # Weight: 12 populated service cards x 16 cages made this 30k tris; dense cards use the lite cage (no spring fingers,
    # card-edge slot or pull tab). Hooks cover the pack's default population only (svc1 + central-a, pack ordinals 1-22);
    # the pack's 2 x SFP uplink is UNVERIFIED and has no drawn counterpart.
    sku['lite_ports'] = True
    sku['hook_leds'] = True
    sku['card_hooks'] = {
        'svc1': [(i + 1, f'combo-pon{i + 1}', 'lc-sfp', 'gpon') for i in range(16)],
        'central-a': [None] * 4 + [(17 + i, f'uplink-qsfp28{i + 1}', 'qsfp28', 'qsfp') for i in range(2)]
                     + [(19 + i, f'uplink-sfp28{i + 1}', 'sfp28', 'sfp28') for i in range(4)],
    }
    # The official 482.6 mm figure is the complete 19-inch width; adding
    # generic ears would exceed the verified envelope.
    sku['ears'] = False
    sku['screws'] = False
    return sku


def raisecom_iscom6860():
    """Exact ISCOM6860-10 base chassis from Raisecom Hardware Description Rel_03.

    The 443 x 266 x 237 mm W x H x D figure excludes panels, screws and rack
    brackets. Figures 1-1 through 1-3 establish a left full-height fan frame,
    top power/uplink row, seven service rows and two bottom control rows. The
    bay sizes are the exact per-card envelopes from Chapter 3; gaps and small
    face offsets are authored because the guide is not mechanical CAD.
    """
    W, H, L = 443, 266, 237
    sku = _rack('raisecom-iscom6860', 'raisecom', W, H, L, 'ISCOM6860-10', [],
                brand={'logo': (-204, 119, 4.0), 'title': (-204, 107, 2.0, 'c'), 'line': None})

    # The card cage is exactly 392 mm wide beside the exact 36.8 mm fan tray.
    # Remaining width is the verified chassis structure, not stretched cards.
    card_x, fan_x = 11.3, -203.1
    top_z = 112.75
    service_z = (87.0, 62.5, 38.0, 13.5, -11.0, -35.5, -60.0)
    control_z = (-85.75, -112.75)
    sku['module_slots'] = [
        ('fan1', fan_x, 0, 36.8, 264.3),
        ('psu2', -136.2, top_z, 97, 25),
        ('psu1', -39.2, top_z, 97, 25),
        ('upl', 106.3, top_z, 195, 25),
        *[(f'svc{i}', card_x, z, 392, 22.5) for i, z in enumerate(service_z, 1)],
        ('smc2', card_x, control_z[0], 392, 25),
        ('smc1', card_x, control_z[1], 392, 25),
    ]
    sku['module_bases'] = {
        'fan1': (36.8, 264.3), 'psu1': (97, 25), 'psu2': (97, 25),
        'upl': (195, 25), 'smc1': (392, 25), 'smc2': (392, 25),
        **{f'svc{i}': (392, 22.5) for i in range(1, 8)},
    }
    # Blank covers keep unpopulated bays service-safe. Default modules added
    # by the frontend sit in front of these shallow plates at exact scale.
    sku['card_face_swatch'] = 'ear-silver'
    sku['card_faces'] = {
        slot_id: (slot_id.upper(), [])
        for slot_id in ('psu1', 'psu2', 'upl', 'svc1', 'svc2', 'svc3', 'svc4',
                        'svc5', 'svc6', 'svc7', 'smc1', 'smc2')
    }
    sku['card_handle_swatch'] = 'nickel'
    sku['front'] += [
        ('line', -184.7, -131, -184.7, 131, .8, 'ink_dim'),
        ('text', 11.3, 128, '12  POWER     11  POWER             10  UPLINK', 1.25, 'c', 'ink_dim'),
        ('text', 11.3, -130, '2  CONTROL / STANDBY        1  CONTROL / ACTIVE', 1.25, 'c', 'ink_dim'),
        ('text', -204, -122, 'FAN 13', 1.25, 'c', 'ink_dim'),
    ]
    sku['rear'] = [
        ('vents', -211, -124, 211, 124, 7.0, 3.3, 'hex'),
        ('text', -205, 127, 'ISCOM6860-10', 1.7, 'l', 'ink_dim'),
    ]
    sku['screws'] = False
    sku['front_access'] = 'fan frame, supplies and boards are all at the front (hardware description Rel_03, figures 1-1 to 1-3)'
    return sku


def raisecom_iscom6800e7():
    """Current ISCOM6800E-7: exact 442 x 263.9 x 242.7 mm chassis.

    The live 2026 Raisecom page verifies 13 slots, seven service slots, two
    uplink/control slots, two PSU modules and one fan tray.  The nine card rows
    and right-side fan/pull panel follow the manufacturer's current product
    image; connector offsets are proportional because no mechanical CAD is
    public.
    """
    W, H, L = 442, 263.9, 242.7
    brand = {'logo': (185, 72, 4.5), 'title': (185, 61, 2.2, 'c'), 'line': None}
    sku = _rack('raisecom-iscom6800e-7', 'raisecom', W, H, L, 'ISCOM6800E-7', [], brand=brand)

    service_z = (75, 53, 31, -47, -69, -91, -113)
    control_z = (3, -19)
    slot_rows = (
        ('svc1', 75), ('svc2', 53), ('svc3', 31),
        ('ctrl1', 3), ('ctrl2', -19),
        ('svc4', -47), ('svc5', -69), ('svc6', -91), ('svc7', -113),
    )
    sku['module_slots'] = [('aux10', -101, 107.5, 206, 36)] + [(slot_id, -25, z, 350, 19) for slot_id, z in slot_rows]
    sku['module_bases'] = {'aux10': (206, 36)}
    sku['module_base'] = (350, 19)
    sku['card_face_swatch'] = 'ear-silver'
    sku['card_faces'] = {slot[0]: (slot[0].upper(), []) for slot in sku['module_slots']}

    # Pack default population (the pack's representative configuration: one 16-port combo service card in svc1 and one
    # control card in ctrl1 with 2 x 100GE + 4 x 25GE); the other slots stay blank plates. The old fully populated
    # shelf (112 SFP+ ...) did not match the pack's interface list.
    service_ports = [(x, service_z[0]) for x in (-168 + i * 18 for i in range(16))]
    control_qsfp = [(x, control_z[0]) for x in (-162, -140)]
    control_sfp = [(x, control_z[0]) for x in (-105, -87, -69, -51)]
    control_rj45 = [(x, control_z[0]) for x in (58, 82, 106, 130)]
    management = [(-183 + i * 25, 108) for i in range(6)]
    sku['ports'] = {
        'sfp': service_ports,
        'qsfp': control_qsfp,
        'sfp28': control_sfp,
        'rj45': [*management, *control_rj45],
    }
    sku['front'] += [
        ('rect', 9, 91, 64, 124, 'ink_dark'),
        ('rect', 70, 91, 125, 124, 'ink_dark'),
        ('text', 36, 86, 'PSU 1', 1.25, 'c', 'ink_dim'),
        ('text', 98, 86, 'PSU 2', 1.25, 'c', 'ink_dim'),
        ('line', 157, -126, 157, 128, .8, 'ink_dim'),
        ('vents', 168, -111, 207, 36, 7.2, 3.2, 'hex'),
        ('text', 185, 48, 'FAN / SYSTEM', 1.25, 'c', 'ink_dim'),
        ('text', 185, 25, 'PWR', 1.15, 'c', 'ink_dim'),
        ('text', 185, 7, 'ALM', 1.15, 'c', 'ink_dim'),
    ]
    sku['extras'] = [
        ('led-green', 202, 25, 'PWR', 0),
        ('led-red', 202, 7, 'ALM', 0),
    ]
    sku['front_handles'] = [(191, -42, 4.2, 62, 'nickel')]
    sku['front_access'] = 'supplies, fan tray and boards are all drawn out at the front (Raisecom product image)'
    sku['rear'] = [('text', -204, 121, 'ISCOM6800E-7', 1.8, 'l', 'ink_dim')]
    sku['screws'] = False
    # Pack (V): 2 PSU modules + 1 fan tray, drawn on the front per the manufacturer image (two top modules, right-side
    # fan/system panel). Module sizes are unpublished, so bay outlines are authored; anchors psu_bay_1/2, fan_bay_1.
    sku['front_frus_list'] = [('psu', 36.5, 107.5, 55, 33), ('psu', 97.5, 107.5, 55, 33), ('fan', 187.5, -58.5, 39, 105)]
    sku['bay_depth'] = 14
    h = Hooks().run('front', 'sfp', 'gpon', 1, service_ports, [f'combo-pon0/1/{i}' for i in range(1, 17)], leds='sfp', slot='slot_svc1')
    h.run('front', 'qsfp28', 'qsfp', 17, control_qsfp, ['uplink-100ge0/1', 'uplink-100ge0/2'], leds='sfp', slot='slot_ctrl-a')
    h.run('front', 'sfp28', 'sfp28', 19, control_sfp, [f'uplink-25ge0/{i}' for i in range(1, 5)], leds='sfp', slot='slot_ctrl-a')
    return _hooked(sku, h)


def nokia_1830_pss32():
    sku = _modular_shelf('nokia-1830-pss32', 'nokia', 439, 622, 279, '1830 PSS-32', 16)
    # the pack's 44 QSFP on eleven boards of four; which slot holds which is UNVERIFIED
    sku['bay_faces'] = [(i, '', [('qsfp', 4)]) for i in range(11)]
    return sku | {'rear_vents': [(-205, -290, 205, 290, 7, 3.2, 'slot')]}


def zte_c620():
    return _olt_shelf(
        'zte-zxa10-c620', 'zte', 442, 88.1, 283.5, 'ZXA10 C620',
        ('svc1', 'svc2', 'ctl1', 'ctl2'), 82,
        rear_frus={'psu': [-82, 0], 'fan': [86]},
    )


def zte_f6600p():
    # Pack: GPON uplink + 4 x GE LAN + Wi-Fi. The old 5th RJ45 at (0, -78) was really the optical port: it is now an SC/APC
    # (pack `pon0` first). FXS/USB exist on the device but have no V count in the pack (port_inventory UNVERIFIED) so they are not drawn.
    # Overall mm are not in the pack (unchanged from the earlier build).
    lan = _grid(4, -36, pitch=24, rows=1, z=-54)
    extras = [('led-green', -42 + i * 12, 72, label, 64) for i, label in enumerate(('PWR', 'PON', 'LOS', 'LAN'))]
    sku = _ap('zte-f6600p', 'zte', 130, 210, 35, 'ZXHN F6600P', lan,
              {'logo': (-48, 92, 7), 'title': (48, 92, 3.0, 'r'), 'line': None}, extras, chamfer=7.0)
    sku['ports']['sc'] = [(0, -78)]
    sku['front'].append(('text', 0, -88, 'PON', 1.25, 'c', 'ink'))
    h = Hooks().port('front', 'sc-apc', 'gpon', 1, 0, -78, 'pon0', role='uplink')
    h.run('front', 'rj45', 'eth', 2, lan, [f'lan{i}' for i in range(1, 5)], leds='rj45')
    h.port('top', 'radio', 'wifi', 6, 0, 0, 'wlan1', virtual=True)
    return _hooked(sku, h)


def arista_7050sx3():
    return _rack('arista-7050sx3', 'arista', 440, 44, 468, '7050SX3-48YC8C', [
        ('sfp28', _grid(48, -206, pitch=13.9), 1), ('qsfp', _grid(8, 128, 192), 49)], 0,
        strip=True) | {'rear_frus': {'psu': [-174, -98], 'fan': [12, 62]}, 'fan_width': 40}


def arista_7050cx3():
    return _rack('arista-7050cx3', 'arista', 440, 44, 468, '7050CX3-32C', [
        ('qsfp', _grid(32, -175, 112), 1), ('sfp', _grid(2, 152, 170), 33)], 0,
        strip=True) | {'rear_frus': {'psu': [-174, -98], 'fan': [10, 56, 102, 148]}, 'fan_width': 40}



def _rows(count, x0, pitch, zs, gap_every=0, gap=0.0):
    """Column-major port centres over explicit row heights `zs` (for panels whose rows are not symmetric about z=0)."""
    n = len(zs)
    return [(x0 + (i // n) * pitch + (((i // n) // gap_every) * gap if gap_every else 0), zs[i % n]) for i in range(count)]


def _tag(front, points, start, size=1.25, off=6.6):
    """A port number above every port (asymmetric multi-row groups, where `_numbers` cannot place them)."""
    front += [('text', x, z + off, str(start + i), size, 'c', 'ink') for i, (x, z) in enumerate(points)]


def _status_leds(x0, rows, names, pitch=9):
    """Two rows of status LEDs with their names under them: rows = ((z, label_z), (z, label_z))."""
    return [(('led-green' if row == 0 and i < 2 else 'led-off'), x0 + pitch * i, rows[row][0], name, rows[row][1])
            for row, group in enumerate(names) for i, name in enumerate(group)]


def fortinet_fg120g():
    # 1RU, 432 x 254 mm (datasheet). Offsets measured on the official datasheet front photo (scale_factor 0.0864 mm/px = 432 mm / 5002 px).
    # Faceplate prints 1-24 odd on top / even below, X1 X3 top / X2 X4 below, HA above MGMT; the SFP block is 17-24 (pack port-sfp1..8).
    extras = [('console', -91.4, -6.0, 'CONSOLE', 3.6), ('usb', -108.0, -4.0, 'USB', 7.5),
              ('rj45', -68.8, -7.4, 'MGMT', -15.7), ('rj45', -68.8, 7.4, 'HA', 15.7),
              ('led-green', -124.0, 1.6, '', 0), ('led-off', -124.0, -2.3, '', 0),
              ('led-off', -124.0, -6.3, '', 0), ('led-green', -124.0, -10.3, '', 0)]
    brand = {'logo': (-177, 8.5, 5.0), 'title': (-198, -2.5, 3.0, 'l'), 'line': None}
    sku = _rack('fortinet-fg120g', 'fortinet-white', 432, 44, 254, 'FortiGate 120G', [
        ('rj45', _grid(16, -45.9, pitch=15.2, gap_every=4, gap=17.0, z=7.4), 1), ('sfp', _grid(8, 135.0, pitch=15.0, z=7.4), 17),
        ('sfp', _grid(4, 96.7, pitch=19.4, z=7.4), 'X')], brand=brand, extras=extras) | {
        'screws': False,
        'rear': [('text', -170, 17.6, 'AC 1', 1.5, 'c', 'ink'), ('text', -110, 17.6, 'AC 2', 1.5, 'c', 'ink'),
                 ('vents', -62, -16, 190, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', -170, 0), ('iec', -110, 0)]}
    return _hook_ports(sku, [('rj45', 16, 'rj45', 'eth', 'port{n}', 'rj45', {}), ('sfp', 8, 'sfp', 'sfp', 'port-sfp{n}', 'sfp', {}), ('sfp', 4, 'sfp', 'sfp', 'x{n}', 'sfp', {'cage': 'sfp+'})])


def paloalto_pa3410():
    # 1RU, 434.9 x 361.4 x 43.2 mm. Offsets measured on the official PA-3410/3420 front-panel figure (scale_factor 0.2334 mm/px = 434.9 mm / 1863 px).
    # Faceplate prints odd on top / even below (1/2 .. 25/26); HSCI is one SFP+ cage; HA1-A above HA1-B; MGT above the RJ-45 console.
    extras = [('sfp', 73.4, 0.0, 'HSCI', 15.5), ('rj45', 96.8, 6.6, 'HA1-A', 15.5), ('rj45', 96.8, -6.6, 'HA1-B', -15.5),
              ('rj45', 119.9, 6.6, 'MGT', 15.5), ('rj45n', 119.9, -6.6, 'CON', -15.5), ('usb', 139.5, 0.0, 'USB', -15.5),
              ('micro', 151.4, 0.0, 'CON', -15.5)]
    extras += _status_leds(163.0, ((6.6, 13.6), (-6.6, -13.6)), (('', '', '', ''), ('', '', '', '')), pitch=4.0)
    brand = {'logo': (-199, 9.5, 4.2), 'title': (-199, -12.5, 2.8, 'l'), 'line': None}
    sku = _rack('paloalto-pa3410', 'paloalto-light', 434.9, 43.2, 361.4, 'PA-3410', [
        ('rj45', _grid(12, -175.4, pitch=14.0, gap_every=4, gap=11.0, z=6.6), 1), ('sfp', _grid(10, -71.1, pitch=14.3, z=6.6), 13),
        ('sfp28', _grid(4, 7.8, pitch=14.7, z=6.6), 23)], brand=brand, extras=extras) | {
        'screws': False, 'rear_frus': {'psu': [-150, 150]},
        'rear': [('text', -150, 19.2, 'PS1', 1.5, 'c', 'ink'), ('text', 150, 19.2, 'PS2', 1.5, 'c', 'ink'),
                 ('vents', -90, -16, 90, 16, 6, 3.0, 'slot')]}
    return _hook_ports(sku, [('rj45', 12, 'rj45', 'eth', 'ethernet1/{n}', 'rj45', {}), ('sfp', 10, 'sfp', 'sfp', 'ethernet1/sfpplus{n}', 'sfp', {'cage': 'sfp+'}), ('sfp28', 4, 'sfp28', 'sfp28', 'ethernet1/sfp28-{n}', 'sfp', {})])


def paloalto_pa5550():
    # 3RU, 439.4 x 756.9 x 132.1 mm. Official PA-5500 hardware guide Figure:
    # scale_factor=0.2432 mm/px (439.4 mm / 1807 px). All data ports occupy
    # two rows low on the face, odd on top and even below.
    zs = (-34.9, -50.8)
    sfp_x = (109.5, 168.5, 226.0, 284.5, 388.0, 465.0, 607.0, 684.0)
    qsfp_x = (795.0, 908.0, 1050.0, 1127.5, 1272.0, 1349.0, 1449.5, 1508.5)
    qdd_x = (1566.0, 1624.5)
    xc, xscale = 930.5, 439.4 / 1807
    sfp28 = [(round((x - xc) * xscale, 1), z) for x in sfp_x for z in zs]
    qsfp = [(round((x - xc) * xscale, 1), z) for x in qsfp_x for z in zs]
    qdd = [(round((x - xc) * xscale, 1), z) for x in qdd_x for z in zs]
    # control cluster right of the QSFP-DD columns (x >= 188) so no connector hole overlaps a data cage (offsets UNVERIFIED)
    extras = _status_leds(188, ((-10, -14.5), (-20, -24.5)), (('PWR', 'STS', 'HA', 'TMP'), ('ALM', 'FAN', 'PS1', 'PS2')), pitch=6.0)
    extras += [('rj45n', 189, -34.9, 'CON', -39.0), ('rj45', 203, -34.9, 'MGT', -39.0),
               ('rj45', 189, -50.8, 'HA1', -55.0), ('usb', 202.5, -50.8, 'USB', -55.0),
               ('micro', 214, -50.8, 'C', -55.0)]
    front = [('logo', 'paloalto', -185, 44, 9.0), ('text', -185, 27, 'PA-5550', 6.0, 'l', 'ink'),
             ('line', -185, 20, 45, 20, .45, 'accent'), ('text', -185, 12, 'Next-Generation Firewall', 2.4, 'l', 'ink_dim'),
             ('text', -154, -28.0, 'SFP28 1-16', 1.4, 'l', 'ink_dim'), ('text', -28, -28.0, 'QSFP28 17-32', 1.4, 'l', 'ink_dim'),
             ('text', 158, -28.0, '33-36', 1.4, 'c', 'ink_dim'), ('text', 176, 12, 'PA-5550', 5.0, 'r', 'ink_dark')]
    _tag(front, sfp28, 1)
    _tag(front, qsfp, 17)
    _tag(front, qdd, 33)
    for _, x, z, label, label_z in extras:
        if label:
            front.append(('text', x, label_z, label, 1.2, 'c', 'ink_dim'))
    # rear centres off the 482.6 mm wide figure, brought to the 439.4 mm body: at the figure's scale the outer bays left the plate
    psu = [(-175, -42.2), (-87.5, -42.2), (75.5, -42.2), (163, -42.2)]
    fan = [(-175, 31.7), (-87.5, 31.7), (0, 31.7), (87.5, 31.7), (175, 31.7)]
    rear = [('text', x, -59.0, f'PSU {i + 1}', 1.5, 'c', 'ink') for i, (x, _) in enumerate(psu)]
    sku = {'prefix': 'paloalto-pa5550', 'skin': 'paloalto', 'W': 439.4, 'H': 132.1, 'L': 756.9,
            'ports': {'sfp28': sfp28, 'qsfp': qsfp, 'qsfpdd': qdd}, 'front': front, 'rear': rear,
            'top': [('vents', -200, -340, 200, 340, 7, 3.2, 'slot'), ('rect', 100, -360, 200, -320, 'sticker'),
                    ('text', 150, -340, 'PA-5550', 2.2, 'c', 'ink_dark')],
            'extras': extras, 'bays': [], 'screws': False,
            'rear_frus': {'psu': psu, 'fan': fan}, 'psu_wh': (86, 40), 'fan_wh': (82, 56)}
    h = Hooks().run('front', 'sfp28', 'sfp28', 1, sfp28, [f'ethernet1/{i}' for i in range(1, 17)], 'sfp')
    h.run('front', 'qsfp', 'qsfp', 17, qsfp, [f'ethernet1/qsfp{i}' for i in range(1, 17)], 'sfp')
    h.run('front', 'qsfp', 'qsfp', 33, qdd, [f'ethernet1/qsfpdd{i}' for i in range(1, 5)], 'sfp', cage='qsfp-dd')
    return _hooked(sku, h)


def ubiquiti_udm_pro():
    # 1RU, 442.4 x 43.7 x 285.6 mm (official Quick Start Guide). The front
    # image gives scale_factor=0.6633 mm/px (442.4 mm / 667 px). LAN1-8 are
    # odd-top/even-bottom; the lower SFP+ is LAN (printed 11) and the upper
    # SFP+ is Internet (printed 10), although pack order is SFP+LAN then WAN.
    lan = [(x, z) for x in (-95.6, -79.7, -64.1, -48.2) for z in (6.8, -6.8)]
    wan = (174.1, -5.7)
    sfp_lan, sfp_wan = (192.4, -7.9), (192.4, 7.6)
    extras = [('lcm', -205, 0, '', 0), ('led-green', 194, 17, 'PSU', 22), ('led-off', 201, 17, 'RPS', 22),
              ('led-off', 208, 17, 'HDD', 22), ('reset', 218, -5, 'RESET', -11)]
    notes = [('text', x, z + (8.0 if z > 0 else -8.0), str(i + 1), 1.25, 'c', 'ink')
             for i, (x, z) in enumerate(lan)]
    notes += [('text', wan[0], -15.0, '9', 1.25, 'c', 'ink'), ('text', sfp_lan[0], -17.0, '11', 1.25, 'c', 'ink'),
              ('text', sfp_wan[0], 17.0, '10', 1.25, 'c', 'ink')]
    sku = _rack('ubiquiti-udm-pro', 'ubiquiti', 442.4, 43.7, 285.6, 'UDM-Pro', [],
                brand={'logo': (150, 13, 5.6), 'title': (150, 3, 2.8, 'l'), 'line': None},
                # HDD bay must stay clear of LAN7/8 (x -48.2 +-6): the old 132 mm bay swallowed their holes (RC18 F-01)
                extras=extras, notes=notes, bays=[('hdd', 24, 0, 96, 30, 'HDD')])
    sku = sku | {'atlas_w': 4096, 'screws': False, 'ports': {'rj45': lan + [wan], 'sfp': [sfp_lan, sfp_wan]},
                  # Keep the drawn cages independently countable in the GLB; the
                  # eight LAN hooks alone previously hid a stale six-cage mesh.
                  'named_port_parts': {
                      'rj45': [f'lan_rj45_cage_{i:02d}' for i in range(1, 9)] + ['wan_rj45_cage'],
                  },
                  'rear': [('text', 160, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('text', 125, 12.4, 'RPS', 1.5, 'c', 'ink'),
                           ('vents', -190, -16, 100, 16, 6, 3.0, 'slot')],
                  'rear_parts': [('iec', 160, 0), ('rps', 125, 0)]}
    h = Hooks().run('front', 'rj45', 'eth', 1, lan, [f'LAN{i}' for i in range(1, 9)], 'rj45')
    h.port('front', 'rj45', 'eth', 9, *wan, 'WAN', 'rj45', role='wan')
    h.run('front', 'sfp', 'sfp', 10, [sfp_lan, sfp_wan], ['SFP+LAN', 'SFP+WAN'], 'sfp', cage='sfp+')
    h.items.append({'t': 'empty', 'name': 'scr_main', 'plane': 'front', 'x': -205, 'z': 0,
                    'extras': {'kind': 'lcm', 'w_mm': 27.0, 'h_mm': 15.0}})
    return _hooked(sku, h)


def ubiquiti_usw_pro_48():
    # 1RU, 442 x 285 x 44 mm (techspecs). LCM at the left, 48 GbE in two rows of 24 (a gap every 12 columns), 4 SFP+; fanless.
    brand = {'logo': (-204, -15.5, 3.0), 'title': (-196, -15.5, 2.2, 'l'), 'line': None}
    # Offsets measured on the official techspecs front photo (scale_factor 0.1896 mm/px = 442.4 mm / 2334 px); faceplate prints odd top / even below, 49/51 top, 50/52 below.
    sku = _rack('ubiquiti-usw-pro-48', 'ubiquiti', 442, 44, 285, 'USW-Pro-48', [
        ('rj45', _grid(48, -175.7, pitch=14.0, gap_every=6, gap=3.2, z=7.0), 1), ('sfp', _grid(4, 176.3, pitch=16.0, z=7.0), 49)],
        brand=brand, extras=[('lcm', -204, 0, '', 0)]) | {
        'screws': False,
        'rear': [('text', 150, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('text', 110, 12.4, 'RPS', 1.5, 'c', 'ink')],
        'rear_parts': [('iec', 150, 0), ('rps', 110, 0)]}
    sku = _hook_ports(sku, [('rj45', 48, 'rj45', 'eth', 'eth{n}', 'rj45', {}), ('sfp', 4, 'sfp', 'sfp', 'sfp+{n}', 'sfp', {'cage': 'sfp+'})])
    # LCM glass = the drawn bezel window (30x18 outer, 3 mm bezel); pixel grid is UNVERIFIED so px is omitted (frontend default).
    sku['hooks'].append({'t': 'empty', 'name': 'scr_main', 'plane': 'front', 'x': -204, 'z': 0, 'extras': {'kind': 'lcm', 'w_mm': 27.0, 'h_mm': 15.0}})
    return sku


def aruba_2930f():
    # JL256A 48G PoE+ 4SFP+: 1RU, 442.5 x 304.2 x 43.9 mm (HPE datasheet). Brand + LED cluster + console at the left, 48 RJ-45, 4 SFP+.
    names = ('GLOBAL', 'UID', 'SPEED', 'PoE', 'USR')
    extras = [(('led-green' if i == 0 else 'led-off'), -213 + 8 * i, -3.5, name, -8.0) for i, name in enumerate(names)]
    extras += [('button', -213, -15.5, '', 0), ('rj45n', -199, -15.5, '', 0), ('micro', -183, -15.5, '', 0),
               ('reset', -172, -15.5, '', 0)]
    brand = {'logo': (-216, 12.0, 4.6), 'title': (-216, 5.6, 2.0, 'l'), 'line': None}
    return _rack('aruba-2930f', 'aruba', 442.5, 43.9, 304.2, 'Aruba 2930F JL256A', [
        ('rj45', _grid(48, -158, pitch=12.9, gap_every=12, gap=3.5), 1), ('sfp', _grid(4, 162, pitch=15.4), 49)],
        brand=brand, extras=extras) | {
        'button_action': 'mode',  # beside the GLOBAL/UID/SPEED/PoE/USR lights; its name is UNVERIFIED
        'screws': False,
        'rear': [('text', 170, 12.4, 'AC', 1.5, 'c', 'ink'), ('vents', -190, -16, 120, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', 170, 0)]}


def _unifi_ap(prefix, W, H, model, edge, ring):
    # Ceiling disc, diameter x height from techspecs; one RJ-45 uplink on the rim, mark in the centre of the face.
    brand = {'logo': (-17, 0, 8.0), 'title': (0, 0, 1, 'l'), 'line': None}
    return _ap(prefix, 'ubiquiti-ap', W, H, W, model, [(0, 0)], brand) | {
        # side view on the tech specs page: the seam 8.2 of 35 mm (U6 Pro) and 13.6 of 46 mm (U7 Pro) above the back; front view: light ring 0.42 / 0.39 of the width
        'round': True, 'round_logo': (0, 0, 46, 11), 'top': [], 'ap_profile': _dome(H, edge), 'ap_rings': [(ring, 2.2, 'led-blue')], 'underside': ('reset',)}


def ubiquiti_u6_pro():
    return _unifi_ap('ubiquiti-u6-pro', 197, 35, 'U6 Pro', 8.2, .42)


def ubiquiti_u7_pro():
    # S4 hooks (preview): pack interfaces 1-3 are virtual radios (top-plane anchors, z = depth offset), 4 = eth0, the single 1/2.5 GbE RJ-45.
    # The builder draws that jack in a rim plate (-Y); the official bottom view shows it in an underside recess, so the model is NOT verified.
    h = Hooks()
    for i, name in enumerate(('radio-2g4', 'radio-5g', 'radio-6g')):
        h.port('top', 'radio', 'wifi', i + 1, (i - 1) * 40, 0, name)
    h.port('rim', 'rj45', 'eth', 4, 0, 0, 'eth0', role='uplink')
    h.led('top', 'led_sys_status', 0, 0, kind='ring', colors=['white', 'blue'])
    return _unifi_ap('ubiquiti-u7-pro', 206, 46, 'U7 Pro', 13.6, .39) | {'hooks': h.items}


SFF = (13.6, 70.0)      # face of a 2.5-inch drive carrier on edge: 24 of them fill a 2U front


def _server(prefix, skin, W, H, L, model, drives, columns, drive_kind='2.5', psus=2, slots=(), bay_wh=None):
    """Dense server/storage chassis; undocumented small offsets are proportional cues."""
    rows, control_w = math.ceil(drives / columns), 48
    bay_w = min(36 if drive_kind in ('2.5', 'u2', 'u3') else 28, (W - control_w - 18) / columns - 2)
    bay_h = min(24 if drive_kind != 'e1s' else 13, (H - 12) / rows - 2)
    if bay_wh:
        bay_w, bay_h = bay_wh
    x0, z0 = -W / 2 + 10 + bay_w / 2, H / 2 - 7 - bay_h / 2
    bays = [('drive', x0 + (i % columns) * (bay_w + 2), z0 - (i // columns) * (bay_h + 2), bay_w, bay_h, str(i + 1))
            for i in range(drives)]
    cx = W / 2 - 25
    extras = [('button', cx, H * .20, 'PWR', H * .20 - 6), ('led-blue', cx + 10, H * .20, 'ID', H * .20 - 6),
              ('usb', cx, -H * .16, 'USB', -H * .16 - 7)]
    drive_left, drive_right = x0 - bay_w / 2 - 4, x0 + (columns - 1) * (bay_w + 2) + bay_w / 2 + 4
    front = [('logo', skin, cx - 18, H / 2 - 7, 4.8), ('text', cx - 18, H / 2 - 14, model, 2.4, 'c', 'ink'),
             ('frame', drive_left, -H / 2 + 4, drive_right, H / 2 - 4, .8, 'ink_dim')]
    if skin == 'dell':
        # Draw the perforated bezel first so its holes cannot overwrite the
        # model label that sits on top of it.
        front[0:0] = [('vents', drive_right + 6, -H / 2 + 7, W / 2 - 8, H / 2 - 7, 6, 3.0, 'hex'),
                      ('line', drive_right + 3, -H / 2 + 5, drive_right + 3, H / 2 - 5, 1.1, 'accent')]
    elif skin == 'lenovo':
        front += [('rect', W / 2 - 48, -H / 2 + 4, W / 2 - 42, H / 2 - 4, 'accent'),
                  ('line', drive_right + 3, -H / 2 + 5, drive_right + 3, H / 2 - 5, .8, 'accent')]
    elif skin in ('supermicro', 'gigabyte', 'inspur', 'qct', 'wiwynn'):
        front += [('line', drive_left, H / 2 - 3, drive_right, H / 2 - 3, .8, 'accent')]
    else:
        front += [('line', drive_left, -H / 2 + 3, drive_right, -H / 2 + 3, .8, 'accent')]
    rear = [('text', -W / 2 + 18, H / 2 - 6, 'REDUNDANT POWER', 1.3, 'l', 'ink_dim'),
            ('vents', -40, -H / 2 + 5, W / 2 - 8, H / 2 - 5, 6, 3.0, 'slot')]
    top = [('vents', -W / 2 + 16, -L / 2 + 22, W / 2 - 16, L / 2 - 22, 7, 3.2, 'slot'),
           ('text', 0, 0, model, 2.2, 'c', 'ink_dim')]
    psu_x = [-W / 2 + 42 + 76 * i for i in range(psus)]
    return {'prefix': prefix, 'skin': skin, 'W': W, 'H': H, 'L': L, 'front': front, 'rear': rear, 'top': top,
            'ports': {}, 'extras': extras, 'bays': bays, 'rear_frus': {'psu': psu_x}, 'psu_wh': (68, min(34, H - 8)),
            'rear_slots': slots, 'screws': True, 'drive_kind': drive_kind}


def _hooked(sku, hooks, **over):
    """Attach interaction hooks (and switch the builder to LED quads); `over` replaces keys of the base SKU."""
    return sku | {'hooks': hooks.items, 'hook_leds': True, **over}


def _hook_ports(sku, plan, **over):
    """S2 flagship hooks from the SKU's own port coordinates: plan rows = (kind, count, conn, pack_type, ifname_fmt, leds, extra)
    consumed in pack order, so ordinal N == pack interface N. Console/MGMT/HA are not pack ports, so they get no hook."""
    pts = {k: list(v) for k, v in sku['ports'].items()}
    h, n = Hooks(), 1
    for kind, count, conn, ptype, fmt, leds, extra in plan:
        take, pts[kind] = pts[kind][:count], pts[kind][count:]
        assert len(take) == count, (sku['prefix'], kind)
        h.run('front', conn, ptype, n, take, [fmt.format(n=i + 1) for i in range(count)], leds, **extra)
        n += count
    return _hooked(sku, h, **over)


def _frame(x0, z0, x1, z1, tone='ink_dim'):
    return ('frame', x0, z0, x1, z1, .6, tone)


def dell_r760():
    # R760: rear LOM 2 x RJ45 (eno1-2), OCP 3.0 card with 2 x SFP28, PCIe low-profile bracket with 2 x QSFP.
    # Inventory = pack port_inventory (V, Dell ISM nic-port-specifications, one configuration); mm offsets authored.
    sku = _server('dell-r760', 'dell', 482, 86.8, 772.1, 'PowerEdge R760', 24, 24, 'u3', bay_wh=SFF)
    h = Hooks().run('rear', 'rj45', 'eth', 1, [(-50, -26), (-34, -26)], ('eno1', 'eno2'), leds='rj45', role='mgmt')
    h.run('rear', 'sfp28', 'sfp28', 3, [(7, -26), (33, -26)], ('ens1f0', 'ens2f0'), leds='sfp', role='data-nic', card='ocp3')
    h.run('rear', 'qsfp', 'qsfp', 5, [(120, 18), (120, -18)], ('ens1f-100g', 'ens2f-100g'), leds='sfp', role='data-nic', card='pcie-lp')
    rear = sku['rear'][:1] + [('text', -42, -12, 'LOM', 1.3, 'c', 'ink'), ('text', 20, -12, 'OCP 3.0', 1.3, 'c', 'ink'),
                              _frame(-18, -35, 58, -17), ('text', 120, 44.5, 'PCIe', 1.3, 'c', 'ink'), _frame(109, -41, 131, 41),
                              ('vents', 150, -38, 232, 38, 6, 3.0, 'slot')]
    return _hooked(sku, h, rear=rear, rear_parts=[('rj45', -50, -26), ('rj45', -34, -26), ('sfp28', 7, -26), ('sfp28', 33, -26),
                                                  ('qsfp', 120, 18), ('qsfp', 120, -18)])


def lenovo_sr650_v4():
    # 2U, 445 (body) x 796 x 87 mm (pubs.lenovo.com mechanical; 796 = with latches, bezel removed). Front: 24 x 2.5-inch bays in ONE row numbered 0-23
    # (official Lenovo Press front figure, scale_factor 0.4335 mm/px = 482 mm width with latches / 1112 px; USB, mini-DP and operator panel sit in the
    # rack ears, outside the 445 mm body, so they are not modelled). Rear: measured on the official rear figure, scale_factor 0.4049 mm/px = 445 mm / 1099 px.
    W, H, L = 445, 87, 796
    fs, bay_w, bay_h = 17.41, 15.2, 70.2
    bays = [('drive', -198.7 + i * fs, -2.8, bay_w, bay_h, str(i)) for i in range(24)]
    front = [('logo', 'lenovo', -205, -40.4, 3.0), ('text', -190, -40.4, 'ThinkSystem SR650 V4', 2.0, 'l', 'ink')]
    front += [('text', x, 38.0, label, 1.5, 'c', 'ink_dim') for _, x, _, _, _, label in bays]
    psus = [(-178.7, -21.5), (179.0, -21.5)]
    rows = (30.0, 10.1, -9.7)  # PCIe slots 1-10: riser 1 (2 low-profile), 2 and 3 (3 full-height), 4 (2 low-profile)
    ids = (('r1s1', -173.5, 0, 60.3), ('r1s2', -173.5, 1, 60.3), ('r2s1', -74.7, 0, 100.4), ('r2s2', -74.7, 1, 100.4), ('r2s3', -74.7, 2, 100.4),
           ('r3s1', 67.1, 0, 100.4), ('r3s2', 67.1, 1, 100.4), ('r3s3', 67.1, 2, 100.4), ('r4s1', 181.6, 0, 60.3), ('r4s2', 181.6, 1, 60.3))
    slots = tuple((sid, x, rows[r], w, 13.5) for sid, x, r, w in ids) + (('ocp1', -92.9, -32.0, 69.6, 16.2), ('ocp2', 91.8, -32.0, 69.6, 16.2))
    rear = [('text', -178.7, -1.5, 'PSU 1', 1.4, 'c', 'ink_dim'), ('text', 179.0, -1.5, 'PSU 2', 1.4, 'c', 'ink_dim'),
            ('text', 19.7, -41.2, 'XCC', 1.2, 'c', 'ink_dim'), ('text', -92.9, -41.8, 'OCP 1', 1.2, 'c', 'ink_dim'),
            ('text', 91.8, -41.8, 'OCP 2', 1.2, 'c', 'ink_dim')]
    top = [('vents', -W / 2 + 16, -L / 2 + 22, W / 2 - 16, L / 2 - 22, 7, 3.2, 'slot'), ('text', 0, 0, 'ThinkSystem SR650 V4', 2.2, 'c', 'ink_dim')]
    sku = _server('lenovo-sr650-v4', 'lenovo', W, H, L, 'ThinkSystem SR650 V4', 24, 24, 'u3', slots=slots) | {'bay_tab': 'tab-red', 'bay_latch': 'drive-caddy', 'bay_perf': True}
    # Pack interface 1 = mgmt-eth0 = the dedicated XCC RJ45 (only chassis-resident pack port; USB/VGA are not topology ports).
    h = Hooks().port('rear', 'rj45', 'eth', 1, 19.7, -33.2, 'mgmt-eth0', 'rj45', role='mgmt')
    return _hooked(sku | {'bays': bays, 'front': front, 'extras': [], 'rear': rear, 'top': top, 'slot_depth': 8,
                          'rear_frus': {'psu': psus}, 'psu_wh': (77.7, 42.1),
                          'rear_parts': [('rj45', 19.7, -33.2), ('usb', 1.9, -28.3), ('usb', 1.9, -36.0), ('vga', -29.7, -33.2)]}, h)


def supermicro_sys112():
    # 1U 437 x 43 x 747 (V). Rear (V: manual rear-view table): DC-SCM BMC GbE, 2 x USB-A, USB-C/UART, mini-DP; AIOM slot, 2 PSU.
    # PCIe FHHL slots are not drawn (no pack interface, no V position); mm offsets authored.
    sku = _server('supermicro-sys112', 'supermicro', 437, 43, 747, 'SYS-112C-TN', 12, 12)
    h = Hooks().port('rear', 'rj45', 'eth', 1, 195, 10, 'bmc0', 'rj45', role='mgmt')
    h.port('rear', 'usb-a', 'usb', 2, 172, 10, 'usb1').port('rear', 'usb-a', 'usb', 3, 150, 10, 'usb2')
    h.port('rear', 'usb-c', 'usb', 4, 195, -10, 'usb3', uart=True).port('rear', 'mini-dp', 'mini-dp', 5, 172, -10, 'mdp0')
    rear = sku['rear'][:1] + [('text', 195, 17, 'BMC', 1.2, 'c', 'ink'), ('text', -25, 16, 'AIOM', 1.3, 'c', 'ink'),
                              ('vents', -60, -19, 120, -9, 6, 3.0, 'slot')]
    return _hooked(sku, h, rear=rear, rear_slots=(('aiom', -25, 0, 76, 16),), slot_depth=10,
                   rear_parts=[('rj45', 195, 10), ('usb', 172, 10), ('usb', 150, 10), ('usbc', 195, -10), ('mdp', 172, -10)])


def gigabyte_r264():
    # 2U 438 x 87.5 x 710 (V). Rear (V: datasheet + manual): LAN, management LAN, 2 x USB, mini-DP, 2 x OCP 3.0 slots, 2 PSU;
    # 2 more USB on the front panel. pack ordinals: lan0, mlan0, usb1-2 (rear), usb3-4 (front), mdp0. mm offsets authored.
    sku = _server('gigabyte-r264', 'gigabyte', 438, 87.5, 710, 'R264-S30-AAV1', 12, 4, '3.5')
    cx = 438 / 2 - 25
    h = Hooks().port('rear', 'rj45', 'eth', 1, 160, 22, 'lan0', 'rj45', role='data')
    h.port('rear', 'rj45', 'eth', 2, 160, -22, 'mlan0', 'rj45', role='mgmt')
    h.port('rear', 'usb-a', 'usb', 3, 125, 22, 'usb1').port('rear', 'usb-a', 'usb', 4, 125, -22, 'usb2')
    h.port('front', 'usb-a', 'usb', 5, cx, -14.0, 'usb3').port('front', 'usb-a', 'usb', 6, cx, -28.0, 'usb4')
    h.port('rear', 'mini-dp', 'mini-dp', 7, 92, 0, 'mdp0')
    rear = sku['rear'][:1] + [('text', 160, 31, 'LAN', 1.2, 'c', 'ink'), ('text', 160, -13, 'MLAN', 1.2, 'c', 'ink'),
                              ('text', -10, 36, 'OCP 3.0', 1.3, 'c', 'ink'), ('vents', 185, -38, 208, 38, 6, 3.0, 'slot')]
    extras = sku['extras'] + [('usb', cx, -28.0, '', 0)]
    return _hooked(sku, h, rear=rear, extras=extras, slot_depth=10, rear_slots=(('ocp1', -10, 22, 76, 18), ('ocp2', -10, -22, 76, 18)),
                   rear_parts=[('rj45', 160, 22), ('rj45', 160, -22), ('usb', 125, 22), ('usb', 125, -22), ('mdp', 92, 0)])


def _ocp_server(prefix, skin, W, H, L, model, drives, columns, drive_kind, ocp_ids, bmc_x=160):
    """2U server whose rear has one dedicated BMC RJ45 and OCP NIC 3.0 slots (pack: `mgmt-eth0`, `ocp-nic*`); the
    NIC ports live in the OCP module, so each slot is a `port_NNN` anchor (conn 'ocp3-slot') at the slot centre."""
    sku = _server(prefix, skin, W, H, L, model, drives, columns, drive_kind, bay_wh=SFF)
    slots = tuple((sid, 20, 22 - 44 * i, 76, 18) for i, sid in enumerate(ocp_ids))
    h = Hooks().port('rear', 'rj45', 'eth', 1, bmc_x, 0, 'mgmt-eth0', 'rj45', role='mgmt')
    for i, (sid, x, z, _, _) in enumerate(slots):
        h.port('rear', 'ocp3-slot', 'eth', 2 + i, x, z, f'ocp-nic{i + (len(ocp_ids) > 1)}', role='data-nic', populated=False, slot=f'slot_{sid}')
    rear = sku['rear'][:1] + [('text', bmc_x, 10, 'BMC', 1.2, 'c', 'ink'), ('text', 20, 36, 'OCP 3.0', 1.3, 'c', 'ink'),
                              ('vents', 190, -38, 212, 38, 6, 3.0, 'slot')]
    return _hooked(sku, h, rear=rear, rear_slots=slots, slot_depth=10, rear_parts=[('rj45', bmc_x, 0)])


def inspur_nf5280(): return _ocp_server('inspur-nf5280g7', 'inspur', 435, 87, 800, 'NF5280G7', 24, 24, 'u3', ('ocp1', 'ocp2'))
def qct_d55q(): return _ocp_server('qct-d55q-2u', 'qct', 447, 87.5, 780, 'QuantaGrid D55Q-2U', 24, 24, 'u2', ('ocp1', 'ocp2'))
def wiwynn_sv328r(): return _ocp_server('wiwynn-sv328r', 'wiwynn', 438, 87, 770.2, 'SV328R', 24, 24, 'u2', ('ocp1',))
def netapp_aff_a90():
    # 4U HA pair 447 x 177.8 x 876.3 (V). Two controllers share the rear (A above, B below), two PSUs each inside the
    # controller (V: ONTAP install/PSU docs); per controller 1 mgmt RJ45 + 2 fixed 100GbE cluster/HA QSFP28. The A90 has
    # no front power button, so no front controls are drawn. Stacking order and mm offsets authored.
    sku = _server('netapp-aff-a90', 'netapp', 447, 177.8, 876.3, 'AFF A90', 48, 24, psus=4, bay_wh=SFF)
    zc = (44.0, -44.0)
    h = Hooks()
    for i, (name, z) in enumerate(zip(('mgmt-a', 'mgmt-b'), zc)):
        h.port('rear', 'rj45', 'eth', 1 + i, -20, z, name, 'rj45', role='mgmt', controller='AB'[i])
    for i, (x, z) in enumerate([(40, zc[0]), (75, zc[0]), (40, zc[1]), (75, zc[1])]):
        h.port('rear', 'qsfp28', 'eth', 3 + i, x, z, f'cluster-ha-{i + 1}', 'sfp', role='cluster-ha', controller='AB'[i // 2])
    psus = [(-181.5, zc[0]), (-105.5, zc[0]), (-181.5, zc[1]), (-105.5, zc[1])]
    rear = [('text', -215, 82, 'CONTROLLER A', 1.5, 'l', 'ink_dim'), ('text', -215, -6, 'CONTROLLER B', 1.5, 'l', 'ink_dim'),
            ('line', -218, 0, 218, 0, .8, 'ink_dim'), ('text', -20, 54, 'e0M', 1.2, 'c', 'ink'), ('text', -20, -34, 'e0M', 1.2, 'c', 'ink'),
            ('vents', 110, -80, 215, 80, 6, 3.0, 'slot')]
    return _hooked(sku, h, rear=rear, extras=[], rear_frus={'psu': psus},
                   rear_parts=[('rj45', -20, zc[0]), ('rj45', -20, zc[1]), ('qsfp', 40, zc[0]), ('qsfp', 75, zc[0]), ('qsfp', 40, zc[1]), ('qsfp', 75, zc[1])])
def ibm_fs5600():
    # rear: two controller canisters, 2 x 1500 W supplies; the pack's four iSCSI ports as two pairs. Places UNVERIFIED.
    sku = _server('ibm-fs5600', 'ibm', 482, 42.7, 876, 'FlashSystem 5600', 12, 12, 'e1s')
    return sku | {'rear_parts': [('rj45', x, 0) for x in (30, 46, 130, 146)], 'rear': [('text', 38, 10, 'CANISTER 1', 1.4, 'c', 'ink'),
                  ('text', 138, 10, 'CANISTER 2', 1.4, 'c', 'ink'), ('vents', 160, -16, 230, 16, 6, 3.0, 'slot'), ('vents', 62, -16, 116, 16, 6, 3.0, 'slot'), ('vents', -30, -16, 16, 16, 6, 3.0, 'slot')]}


def pure_x70_r5():
    # 3U, two controllers one above the other, one C20 inlet each side (V: 2 x IEC 60320-C20; 2 management + 4 data RJ45 in the pack).
    # Drive carriers fill the front in two rows of ten; which row holds which port is UNVERIFIED.
    sku = _server('pure-x70-r5', 'pure', 482.6, 130.5, 755, 'FlashArray //X70 R5', 20, 10, 'nvme', psus=0, bay_wh=(39.0, 56.0))
    zs = (31.0, -31.0)
    return sku | {'rear_parts': [('c20', x, z) for x, z in zip((-205, 205), (0, 0))] + [('rj45', x, z) for z in zs for x in (20, 40)] + [('rj45', 80, z) for z in zs],
                  'rear': [('text', -205, 14, 'AC 1', 1.6, 'c', 'ink'), ('text', 205, 14, 'AC 2', 1.6, 'c', 'ink'), ('line', -180, 0, 180, 0, .8, 'ink_dim')]
                  + [('text', 50, z + 12, f'CONTROLLER {i}', 1.6, 'c', 'ink') for i, z in enumerate(zs)] + [('text', 80, z - 9, 'MGMT', 1.3, 'c', 'ink_dim') for z in zs]
                  + [('vents', x0, z - 24, x1, z + 24, 6, 3.0, 'slot') for z in zs for x0, x1 in ((-178, 0), (100, 178))]}


def hitachi_vsp_one():
    # 2U, 24 drives, two active-active controllers (V); the data sheet states up to 32 host ports but no connector, supply or place, so
    # the rear shows the two canisters only.
    sku = _server('hitachi-vsp-one', 'hitachi', 482.6, 87, 852, 'VSP One Block', 24, 24, psus=0, bay_wh=SFF)
    return sku | {'rear_parts': [('slot', 0, z, 440, 36) for z in (20, -20)], 'slot_depth': 3,
                  'rear': [('text', -215, 41, 'CONTROLLER 1 / 2', 1.4, 'l', 'ink_dim')]}


# ---------------------------------------------------------------------------
# R4a rollout: TP-Link, Netgear, D-Link, Zyxel, RUCKUS, H3C, Allied Telesis, FS.com, Moxa.
# Envelopes are the pack's vendor-verified numbers; offsets, colours and LED order are proportional cues.
# ---------------------------------------------------------------------------
def _led_row(x0, z, names, label_z, pitch=8., lit=1):
    return [('led-green' if i < lit else 'led-off', x0 + pitch * i, z, n, label_z) for i, n in enumerate(names)]


def tplink_er8411():
    # 1RU, 440 x 220 x 44 mm (datasheet). Status LEDs, console, two USB and reset at the left; Port1-2 SFP+, Port3 SFP, Port4-11 GbE.
    extras = _led_row(-208, 8.2, ('PWR', 'SYS', 'WAN', 'LAN', 'USB', 'FAN'), 3.4, lit=2)
    extras += [('console', -205, -8.2, 'CONSOLE', -15.0), ('usb', -187, -8.2, 'USB1', -15.0),
               ('usb', -169, -8.2, 'USB2', -15.0), ('reset', -153, -8.2, 'RESET', -15.0)]
    notes = [_divider(-146), ('text', -120, 7.6, 'SFP+', 1.3, 'c', 'ink_dim'), ('text', -96, 7.6, 'SFP', 1.3, 'c', 'ink_dim'),
             ('text', -43.25, 19.6, 'WAN / LAN', 1.4, 'c', 'ink_dim'), ('text', 20, -13.2, 'Omada Gigabit VPN Router', 1.9, 'l', 'ink_dim')]
    brand = {'logo': (20, 9.0, 5.6), 'title': (20, -3.2, 3.6, 'l'), 'line': (20, -8.0, 200)}
    return _rack('tplink-er8411', 'tplink', 440, 44, 220, 'ER8411', [
        ('sfp', [(-128, 0), (-112, 0), (-96, 0)], 1), ('rj45', _grid(8, -66, pitch=15.5), 4)],
        brand=brand, extras=extras, notes=notes) | {
        'screws': False,
        'rear': [('text', 175, 12.4, 'AC 1', 1.5, 'c', 'ink'), ('text', 125, 12.4, 'AC 2', 1.5, 'c', 'ink'),
                 ('vents', -200, -16, 90, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', 175, 0), ('iec', 125, 0)]}


def tplink_sg3428x():
    # 1RU, 440 x 180 x 44 mm, fanless, no PoE. Generic power dot + RJ45 and Micro-USB console at the left, 24 GbE (a gap every 6 columns), 4 SFP+.
    extras = [('led-green', -210, 8.2, 'PWR', 3.4), ('led-off', -202, 8.2, 'SYS', 3.4),
              ('console', -207, -8.2, 'CONSOLE', -15.0), ('micro', -190, -8.2, 'MICRO-USB', -15.0)]
    notes = [_divider(-180), ('text', 158, 19.6, 'SFP+', 1.4, 'c', 'ink_dim'), ('text', 30, -13.2, '24-Port Gigabit L2+ Managed Switch', 1.9, 'l', 'ink_dim')]
    brand = {'logo': (30, 9.0, 5.6), 'title': (30, -3.2, 3.6, 'l'), 'line': (30, -8.0, 120)}
    return _rack('tplink-sg3428x', 'tplink', 440, 44, 180, 'SG3428X', [
        ('rj45', _grid(24, -165, pitch=13.6, gap_every=6, gap=5.0), 1), ('sfp', _grid(4, 150, pitch=16.0), 25)],
        brand=brand, extras=extras, notes=notes) | {
        'screws': False,
        # power socket, grounding terminal and Kensington slot: rear panel of TP-Link's Omada Access Switch installation guide (7100002448)
        'rear': [('text', 170, 12.4, 'AC IN', 1.5, 'c', 'ink')], 'rear_parts': [('iec', 170, 0), ('ground', 140, 0), ('lock', -190, 0)]}



def _anchors(*groups):
    """Click-to-connect order = the pack's interface order: groups of (kind, points) walked in sequence."""
    return [(x, z, kind) for kind, points in groups for x, z in points]


def netgear_m4300():
    # 1RU, 440 x 388 x 44 mm (datasheet). The HIG front panel (scale_factor=0.1546 mm/px,
    # 440 mm / 2846 px) has four 12-port banks, then one stacked 10GBASE-T pair, one stacked
    # SFP+ pair and the front OOB socket at the far right. Rear: RS232/RPS at left, fixed
    # fans, then PSU1 and the optional PSU2 bay.
    groups = [
        _two_row((-181.1, -167.2, -153.1, -139.0, -124.9, -112.1), 7.0),
        _two_row((-95.8, -81.8, -64.5, -50.4, -36.5, -23.5), 7.0),
        _two_row((-3.7, 10.2, 24.3, 38.3, 52.4, 65.2), 7.0),
        _two_row((84.9, 98.8, 112.9, 126.9, 140.8, 153.8), 7.0),
    ]
    ten_g, sfp = _two_row((166.4,), 7.0), _two_row((184.3,), 7.0)
    oob = (204.4, 0)
    extras = [('rj45', *oob, 'OOB', -8.0), ('led-green', -207, 7.0, 'PWR', 1.5),
              ('led-off', -198, 7.0, 'FAN', 1.5), ('led-off', -189, 7.0, 'TEMP', 1.5)]
    notes = [_divider(-102), _divider(-13), _divider(76), ('text', 166.4, 15.4, '10G', 1.4, 'c', 'ink_dim'),
             ('text', 184.3, 15.4, 'SFP+', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (201, 9.2, 4.2), 'title': (218, 15.2, 1.8, 'r'), 'line': None}
    sku = _rack('netgear-m4300', 'netgear', 440, 44, 388, 'M4300-52G-PoE+', [
        ('rj45', groups[0], 1), ('rj45', groups[1], 13), ('rj45', groups[2], 25),
        ('rj45', groups[3], 37), ('rj45', ten_g, 49), ('sfp', sfp, 51)],
        brand=brand, extras=extras, notes=notes)
    h = Hooks()
    for start, points in zip((1, 13, 25, 37), groups):
        h.run('front', 'rj45', 'eth', start, points, [f'eth{i}' for i in range(start, start + 12)],
              'rj45', role='access', poe='poe+')
    h.run('front', 'rj45', 'eth', 49, ten_g, ('eth10g1', 'eth10g2'), 'rj45', role='uplink')
    h.run('front', 'sfp', 'sfp', 51, sfp, ('sfp+1', 'sfp+2'), 'sfp', role='uplink', cage='sfp+')
    h.port('front', 'rj45', 'eth', 53, *oob, 'mgmt-eth0', 'rj45', role='mgmt')
    return _hooked(sku | {
        'screws': False, 'anchors': _anchors(('rj45', sku['ports']['rj45']), ('sfp', sfp), ('rj45', [oob])),
        'rear': [('text', 77, 10.0, 'PSU 1', 1.5, 'c', 'ink'), ('text', 167, 10.0, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', 4, 15.2, 'CONSOLE', 1.3, 'c', 'ink'), ('text', 28, 15.2, 'RPS', 1.3, 'c', 'ink'),
                 ('vents', -125, -16, -8, 16, 6, 3.0, 'slot')],
        'rear_parts': [('console', 4, 0), ('rps', 28, 0)],
        'rear_frus': {'psu': [77, 167]}, 'psu_wh': (68, 34)}, h)


def dlink_dgs3630():
    # 1RU, 441 x 380 x 44 mm (installation guide). Front: LEDs, 44 PoE + 4 combo RJ45 (SFP side drawn beside them), 4 SFP+; MGMT / console / USB / RPS and AC are at the rear.
    extras = _led_row(-212, 8.2, ('PWR', 'CON', 'RPS', 'FAN'), 3.4, pitch=8.5, lit=2)
    notes = [_divider(-180), ('text', 117.5, 19.6, 'COMBO', 1.4, 'c', 'ink_dim'), ('text', 149, 19.6, 'COMBO SFP', 1.4, 'c', 'ink_dim'),
             ('text', 182, 19.6, '10G SFP+', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (-214, -7.0, 3.4), 'title': (-214, -13.4, 1.2, 'l'), 'line': None}
    rj = _grid(48, -170, pitch=12.6, gap_every=12, gap=4.0)
    cmb = _grid(4, 141.5, pitch=14.5)
    sfpp = _grid(4, 174, pitch=16.0)
    sku = _rack('dlink-dgs3630', 'dlink', 441, 44, 380, 'DGS-3630-52PC', [('rj45', rj, 1), ('sfp', cmb, 45), ('sfp', sfpp, 49)],
                brand=brand, extras=extras, notes=notes)
    # Pack (V, installation guide): 44 PoE RJ45 + 4 combo RJ45/SFP + 4 SFP+ on the front, MGMT on the rear. A combo port is ONE
    # logical interface with two connectors, so the 4 combo SFP cages drawn beside the combo jacks share ports 45-48 (`combo_sfp`).
    h = Hooks().run('front', 'rj45', 'eth', 1, rj[:44], [f'eth{i}' for i in range(1, 45)], leds='rj45', role='access')
    for i in range(4):
        h.port('front', 'rj45', 'eth', 45 + i, *rj[44 + i], f'combo{i + 1}', 'rj45', role='access-combo', combo_sfp=[cmb[i][0], cmb[i][1]])
    h.run('front', 'sfp+', 'sfp', 49, sfpp, [f'uplink{i}' for i in range(1, 5)], leds='sfp', role='uplink')
    h.port('rear', 'rj45', 'eth', 53, -140, 0, 'mgmt-eth0', 'rj45', role='mgmt')
    return _hooked(sku, h, **{
        'screws': False, 'anchors': _anchors(('rj45', rj), ('sfp', sfpp)),
        'rear': [('text', -200, 15.2, 'CONSOLE', 1.3, 'c', 'ink'), ('text', -170, 15.2, 'CONSOLE', 1.3, 'c', 'ink'),
                 ('text', -140, 15.2, 'MGMT', 1.3, 'c', 'ink'), ('text', -110, 15.2, 'USB', 1.3, 'c', 'ink'),
                 ('text', 125, 12.4, 'RPS', 1.5, 'c', 'ink'), ('text', 175, 12.4, 'AC IN', 1.5, 'c', 'ink'),
                 ('vents', -80, -16, 90, 16, 6, 3.0, 'slot')],
        'rear_parts': [('console', -200, 0), ('micro', -170, 0), ('rj45', -140, 0), ('usb', -110, 0),
                       ('rps', 125, 0), ('iec', 175, 0)]})


def zyxel_xgs4600():
    # 1RU, 441 x 360 x 44 mm (spec table). Front: LEDs + stack ID window at the left, 48 SFP in two rows, 4 SFP+, OOB RJ45 at the right; console is at the rear, two PSU slots.
    extras = [('led-blue', -212, 8.2, 'LOC', 3.4), ('led-green', -205, 8.2, 'MST', 3.4), ('led-green', -198, 8.2, 'PWR', 3.4),
              ('led-green', -191, 8.2, 'SYS', 3.4), ('rj45', 204, 8.2, 'MGMT', 15.7)]
    notes = [_divider(-185), ('rect', -213, -12.5, -198, -3.5, 'face_inset'), ('text', -205.5, -8, '1', 2.6, 'c', 'ink'),
             ('text', -205.5, -15.2, 'ID', 1.2, 'c', 'ink_dim'), ('text', 178, 19.6, 'SFP+', 1.4, 'c', 'ink_dim')]
    sfp = _grid(48, -176, pitch=14.3)
    sfpp = _grid(4, 170, pitch=16.0)
    brand = {'logo': (-176, 18.8, 3.0), 'title': (-161, 18.8, 1.7, 'l'), 'line': None}
    sku = _rack('zyxel-xgs4600', 'zyxel', 441, 44, 360, 'XGS4600-52F', [('sfp', sfp, 1), ('sfp', sfpp, 49)],
                brand=brand, extras=extras, notes=notes)
    return sku | {
        'screws': False, 'anchors': _anchors(('sfp', sfp), ('sfp', sfpp), ('rj45', [(204, 8.2)])),
        'rear': [('text', -190, 15.2, 'CONSOLE', 1.3, 'c', 'ink'), ('text', 150, 12.4, 'PWR 1', 1.5, 'c', 'ink'),
                 ('text', 190, 12.4, 'PWR 2', 1.5, 'c', 'ink'), ('vents', -150, -16, 100, 16, 6, 3.0, 'slot')],
        'rear_parts': [('console', -190, 0), ('iec', 150, 0), ('iec', 190, 0)]}



def ruckus_icx8200():
    # 1RU, 440 x 370 x 44 mm (datasheet). OOB + console, USB and LEDs at the left; 48 PoE GbE, 4 SFP28; one integrated 525 W AC supply at the rear.
    extras = [('rj45', -208, 8.2, 'MGMT', 15.7), ('console', -192, 8.2, 'CONSOLE', 15.7), ('usb', -207, -8.2, 'USB', -15.0),
              ('led-green', -194, -8.2, 'PWR', -13.6), ('led-off', -187, -8.2, 'DIAG', -13.6)]
    notes = [_divider(-183), ('text', 154, 19.6, 'SFP28', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (186, 8.5, 4.8), 'title': (186, -3.0, 2.0, 'l'), 'line': (186, -7.2, 214)}
    rj, sfp = _grid(48, -174, pitch=12.7, gap_every=12, gap=4.0), _grid(4, 146, pitch=16.0)
    sku = _rack('ruckus-icx8200', 'ruckus', 440, 44, 370, 'ICX 8200-48P', [('rj45', rj, 1), ('sfp28', sfp, 49)],
                brand=brand, extras=extras, notes=notes)
    return sku | {
        'screws': False, 'anchors': _anchors(('rj45', rj), ('sfp', sfp), ('rj45', [(-208, 8.2)])),
        'rear': [('text', 170, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('vents', -200, -16, 120, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', 170, 0)]}


def ruckus_r770():
    # Ceiling AP, 233 x 233 x 59 mm (datasheet). Product pictures on ruckusnetworks.com: a white cover with a flat top and a steep side on a dark base
    # that narrows to the back, the status light in a window at the front edge of the top, the sockets in a row at one edge of the back.
    # Which RJ-45 is the 10G PoE port, and where DC and USB lie in the row, is UNVERIFIED.
    brand = {'logo': (0, 0, 8.0), 'title': (0, 0, 1, 'l'), 'line': None}
    h = Hooks().port('bottom', 'rj45', 'eth', 1, -10, 0, 'eth0', 'rj45', role='uplink').port('bottom', 'rj45', 'eth', 2, 10, 0, 'eth1', 'rj45')
    return _ap('ruckus-r770', 'ruckus-ap', 233, 59, 233, 'R770', [(-10, 0), (10, 0)], brand) | {
        'squircle': 4.6, 'base_sw': 'blank-plate', 'port_panel_y': -56.0, 'underside': ('usb', 'dc'), 'round_logo': (0, 10, 78, 18), 'top': [],
        'ap_profile': [[(.82, 0), (.90, 6), (.94, 14)], [(.965, 14), (.985, 15), (1, 22), (.995, 44), (.985, 48), (.962, 51)],
                       [(.962, 51), (.90, 53.5), (.78, 56.2), (.62, 58.2), (.48, 59), (.46, 59)]],
        'ap_marks': [(0, -107, 20, 5.0, 'jack-plastic'), (0, -107, 8, 1.8, 'led-green')], 'hooks': h.items}



def h3c_s6530x():
    # 1RU, 440 x 400 x 44 mm (hardware information). Front optical field: 48 SFP28 + 8 QSFP28; management, console and USB are at the rear with two PSU and five fan-tray slots.
    extras = [('led-green', -208, 8.2, 'PWR', 3.4), ('led-green', -199, 8.2, 'SYS', 3.4),
              ('led-off', -208, -8.2, 'ALM', -13.6), ('led-off', -199, -8.2, 'FAN', -13.6)]
    notes = [_divider(-190), ('text', 181, 19.6, 'QSFP28', 1.4, 'c', 'ink_dim')]
    sfp, qsfp = _grid(48, -178, pitch=13.5, gap_every=12, gap=3.0), _grid(8, 153, pitch=18.6)
    sku = _rack('h3c-s6530x', 'h3c', 440, 44, 400, 'S6530X-48Y8C', [('sfp28', sfp, 1), ('qsfp', qsfp, 49)],
                logo_x=-140, strip=True, extras=extras, notes=notes)
    fans = [-40 + 42 * i for i in range(5)]
    return sku | {
        'screws': False, 'anchors': _anchors(('sfp', sfp), ('qsfp', qsfp)),
        'rear': [('text', -172, 20.2, 'PSU 1', 1.5, 'c', 'ink'), ('text', -98, 20.2, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', 172, 15.6, 'MGMT', 1.3, 'c', 'ink'), ('text', 172, -15.6, 'CONSOLE', 1.3, 'c', 'ink'),
                 ('text', 196, 5.2, 'USB', 1.3, 'c', 'ink')] + [('text', x, 20.2, f'FAN {i + 1}', 1.4, 'c', 'ink') for i, x in enumerate(fans)],
        'rear_parts': [('rj45', 172, 8.2), ('console', 172, -8.2), ('usb', 196, 0)],
        'rear_frus': {'psu': [-172, -98], 'fan': fans}, 'psu_wh': (68, 34), 'fan_wh': (38, 34)}


def allied_x230():
    # 1RU, 440 x 290 x 44 mm (datasheet). Console and SD slot at the left, 24 PoE+ GbE (gap every 6 columns), 4 SFP; internal AC supply and fan at the rear.
    extras = [('led-green', -210, 8.2, 'PWR', 3.4), ('led-off', -202, 8.2, 'FAULT', 3.4), ('led-off', -194, 8.2, 'PoE', 3.4),
              ('console', -206, -8.2, 'CONSOLE', -15.0), ('sim', -188, -8.2, 'SD', -15.0)]
    notes = [_divider(-180), ('text', 158, 19.6, 'SFP', 1.4, 'c', 'ink_dim'), ('text', 20, -13.2, '24-Port Gigabit PoE+ Edge Switch', 1.9, 'l', 'ink_dim')]
    brand = {'logo': (20, 9.0, 5.4), 'title': (20, -3.2, 3.6, 'l'), 'line': (20, -8.0, 120)}
    return _rack('allied-x230', 'allied', 440, 44, 290, 'x230-28GP', [
        ('rj45', _grid(24, -165, pitch=13.5, gap_every=6, gap=4.0), 1), ('sfp', _grid(4, 150, pitch=16.0), 25)],
        brand=brand, extras=extras, notes=notes) | {
        'screws': False,
        'rear': [('text', 170, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('vents', -200, -16, 100, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', 170, 0)]}


def fs_s5860():
    # 1RU, 442 x 387 x 44 mm (datasheet). 48 SFP+ in two rows, 8 QSFP28, MGMT + console at the right; two hot-swap PSU and four fan modules plus a USB port at the rear.
    extras = [('led-green', -211, 8.2, 'PWR', 3.4), ('led-off', -211, -8.2, 'SYS', -13.6),
              ('rj45', 211, 8.2, 'MGMT', 15.7), ('console', 211, -8.2, 'CONSOLE', -15.0)]
    notes = [_divider(-205), ('text', 163, 19.6, 'QSFP28', 1.4, 'c', 'ink_dim')]
    sfp, qsfp = _grid(48, -196, pitch=13.5, gap_every=12, gap=2.5), _grid(8, 136, pitch=18.2)
    sku = _rack('fs-s5860', 'fs', 442, 44, 387, 'S5860-48SC', [('sfp', sfp, 1), ('qsfp', qsfp, 49)],
                logo_x=-120, strip=True, extras=extras, notes=notes)
    fans = [-30 + 45 * i for i in range(4)]
    return sku | {
        'screws': False, 'anchors': _anchors(('sfp', sfp), ('qsfp', qsfp), ('rj45', [(211, 8.2)])),
        'rear': [('text', -175, 20.2, 'PSU 1', 1.5, 'c', 'ink'), ('text', -100, 20.2, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', 190, 12.4, 'USB', 1.3, 'c', 'ink')] + [('text', x, 20.2, f'FAN {i + 1}', 1.4, 'c', 'ink') for i, x in enumerate(fans)],
        'rear_parts': [('usb', 190, 0)],
        'rear_frus': {'psu': [-175, -100], 'fan': fans}, 'psu_wh': (68, 34), 'fan_wh': (40, 34)}


def moxa_mds_g4028():
    # 296 x 115 x 163.25 mm bare chassis (QIG drawing). Left control block: 2x2 SFP+ (xge1-4), console, USB, LEDs; six vertical 4-port interface modules; two power modules at the rear.
    mod_x = [-2 + 25 * m for m in range(6)]
    ge = [(x, z) for x in mod_x for z in (36, 12, -12, -36)]
    xge = [(-104, 8.5), (-104, -8.5), (-88, 8.5), (-88, -8.5)]
    extras = _led_row(-140, 24, ('PWR1', 'PWR2', 'FAULT', 'MSTR'), 19.4, pitch=11, lit=2)
    extras += [('console', -140, -34, 'CONSOLE', -41.0), ('usb', -122, -34, 'USB', -41.0), ('reset', -102, -34, 'RESET', -41.0)]
    notes = [_divider(-20), ('text', -121, 0, '10G', 1.4, 'c', 'ink_dim')]
    notes += [('frame', x - 11.5, -49, x + 11.5, 49, .35, 'ink_dim') for x in mod_x]
    notes += [('text', x, 53, f'IM{i + 1}', 1.5, 'c', 'ink_dim') for i, x in enumerate(mod_x)]
    notes += [('text', x, z - 7.4, str(n + 1), 1.25, 'c', 'ink') for n, (x, z) in enumerate(ge)]
    notes += [('text', x, z + (7.0 if z > 0 else -7.0), f'X{n + 1}', 1.25, 'c', 'ink') for n, (x, z) in enumerate(xge)]
    brand = {'logo': (-140, 46, 5.6), 'title': (-140, 37.0, 2.6, 'l'), 'line': None}
    sku = _rack('moxa-mds-g4028', 'moxa', 296, 115, 163.25, 'MDS-G4028-L3-4XGS', [], brand=brand, extras=extras, notes=notes)
    return sku | {
        'screws': False, 'ports': {'rj45': ge, 'sfp': xge}, 'anchors': _anchors(('rj45', ge), ('sfp', xge)),
        'rear': [('text', -65, 31, 'PWR 1', 1.5, 'c', 'ink'), ('text', 15, 31, 'PWR 2', 1.5, 'c', 'ink'),
                 ('vents', 70, -45, 140, 45, 7, 3.2, 'slot')],
        'rear_frus': {'psu': [-65, 15]}, 'psu_wh': (66, 50)}


def moxa_edr_g9010():
    # Upright DIN-rail unit, 58 (W) x 105 (D) x 135 (H) mm (datasheet). Eight GbE in two columns of four, two SFP below, LEDs on top; DC terminal block and DIN channel at the back.
    rj = [(x, z) for x in (-14, 14) for z in (30, 9, -12, -33)]
    sfp = [(0, -49), (0, -62)]
    extras = _led_row(-18, 45, ('PWR1', 'PWR2', 'STA', 'FLT'), 41, pitch=12, lit=1)
    notes = [('text', x, z - 7.2, str(n + 1), 1.2, 'c', 'ink') for n, (x, z) in enumerate(rj)]
    notes += [('text', 19, z, f'SFP{n + 1}', 1.2, 'c', 'ink') for n, (_, z) in enumerate(sfp)]
    brand = {'logo': (-9, 60, 4.4), 'title': (0, 53, 2.2, 'c'), 'line': None}
    sku = _rack('moxa-edr-g9010', 'moxa', 58, 135, 105, 'EDR-G9010', [], brand=brand, extras=extras, notes=notes)
    return sku | {
        'screws': False, 'atlas_w': 512, 'ports': {'rj45': rj, 'sfp': sfp}, 'anchors': _anchors(('rj45', rj), ('sfp', sfp)),
        'rear': [('text', 0, 50, 'DIN RAIL', 1.5, 'c', 'ink')], 'rear_parts': [('din', 0, 0)],
        'top': [('vents', -20, -35, 20, 35, 6, 3.0, 'slot')]}


# ---------------------------------------------------------------------------
# R4b firewall rollout. Port counts and envelopes follow the pack's primary-
# source records; millimetre offsets and paint shades remain proportional cues.
# ---------------------------------------------------------------------------
def _firewall(prefix, skin, W, H, L, model, groups, extras=(), notes=(), rear_inlets=1, bays=()):
    sku = _rack(prefix, skin, W, H, L, model, groups, logo_x=W / 2 - 78,
                extras=extras, notes=notes, bays=bays)
    sku['anchors'] = _anchors(*[(kind, points) for kind, points, _ in groups])
    sku['rear'] = [('vents', -W / 2 + 16, -H / 2 + 5, W / 2 - 80, H / 2 - 5, 6, 3.0, 'slot')]
    inlet_x = [W / 2 - 35 - 42 * i for i in range(rear_inlets)]
    sku['rear'] += [('text', x, H / 2 - 5, f'AC {i + 1}', 1.3, 'c', 'ink') for i, x in enumerate(inlet_x)]
    sku['rear_parts'] = [('iec', x, 0) for x in inlet_x]
    return sku


def checkpoint_1800():
    lan, wan, dmz = _grid(18, -145, pitch=14.2), _grid(2, 5, rows=1, pitch=18), [(46, 0)]
    extras = [('micro', -205, 8.2, 'USB-C', 15.6), ('console', -189, 8.2, 'CONSOLE', 15.6)]
    extras += _led_row(-205, -8.2, ('PWR', 'NET', 'MGMT'), -15.0, pitch=10, lit=3)
    return _firewall('checkpoint-1800', 'checkpoint', 430, 44.2, 300, 'Quantum Spark 1800',
                     [('rj45', lan, 1), ('sfp', wan, 1), ('sfp28', dmz, 1)], extras,
                     [('text', 5, 13.8, 'WAN', 1.3, 'c', 'ink_dim'), ('text', 46, 13.8, 'DMZ 10G', 1.3, 'c', 'ink_dim')], 2)


def sophos_xgs3300():
    lan, sfpp, sfp = _grid(8, -75, rows=1, pitch=14.0), _grid(2, 48, rows=1, pitch=16), _grid(2, 88, rows=1, pitch=16)
    extras = [('lcm', -202, 0, 'LCD', -10), ('micro', -175, 8.2, 'USB', 15.6),
              ('console', -159, 8.2, 'COM', 15.6), ('usb', -141, 8.2, 'USB', 15.6),
              ('usb', -124, 8.2, 'USB', 15.6), ('rj45', -105, 8.2, 'MGMT', 15.6)]
    extras += _led_row(-172, -8.2, ('P1', 'P2', 'SSD'), -15.0, pitch=10, lit=3)
    sku = _firewall('sophos-xgs3300', 'sophos', 438, 44, 405, 'XGS 3300',
                     [('rj45', lan, 1), ('sfp28', sfpp, 1), ('sfp', sfp, 3)], extras,
                     [('text', 56, 13.8, 'F1-F2 10G', 1.3, 'c', 'ink_dim'), ('text', 96, 13.8, 'F3-F4', 1.3, 'c', 'ink_dim')], 1)
    sku['rear_parts'].append(('rps', 130, 0))  # connector of the optional external redundant supply (V); its place is UNVERIFIED
    sku['rear'][0] = ('vents', -203, -17, 110, 17, 6, 3.0, 'slot')
    sku['rear'].append(('text', 130, 8, 'EXT PSU', 1.3, 'c', 'ink'))
    return sku


def sonicwall_nsa2800():
    lan, sfp = _grid(16, -112, pitch=14.5), _grid(3, 64, rows=1, pitch=18)
    extras = [('console', -202, 8.2, 'CON', 15.6), ('rj45', 18, 8.2, 'MGMT', 15.6),
              ('usb', 18, -8.2, 'USB', -15), ('usb', 35, -8.2, 'USB', -15)]
    extras += _led_row(-202, -8.2, ('PWR', 'ACT'), -15, pitch=10, lit=2)
    return _firewall('sonicwall-nsa2800', 'sonicwall', 430, 45, 325, 'NSa 2800',
                     [('rj45', lan, 1), ('sfp28', sfp, 17)], extras,
                     [('text', 82, 13.8, '10G SFP+', 1.3, 'c', 'ink_dim')], 2)


def _watchguard(prefix, model, sfp_count, extra_rj45=0):
    rj = _grid(12 + extra_rj45, -120, pitch=14.0)
    sfp = _grid(sfp_count, -16, pitch=16.0)
    extras = [('console', -145, -8.2, 'SERIAL', -15), ('usb', 118, 8.2, 'USB', 15.6),
              ('usb', 136, 8.2, 'USB', 15.6)] + _led_row(-145, 8.2, ('PWR', 'ARM', 'SSD'), 15.6, pitch=10, lit=2)
    sku = _firewall(prefix, 'watchguard', 310, 44, 440, model,
                     [('rj45', rj, 1), ('sfp', sfp, 1)], extras,
                     [('text', -8 + 4 * sfp_count - 8, 15.6, 'SFP / SFP+', 1.3, 'c', 'ink_dim')], 1)
    # rear: power switch, C14 inlet, bay of the optional 73.5 x 40 mm redundant supply WG9037 and fans (V, hardware guide; places UNVERIFIED)
    return sku | {'rear_parts': [('iec', 125, 0), ('switch', 98, 0), ('bay', -110, 0, 73.5, 40)],
                  'rear': [('vents', -66, -17, 84, 17, 6, 3.0, 'hex'), ('text', 125, 17, 'AC', 1.3, 'c', 'ink')]}


def watchguard_m395(): return _watchguard('watchguard-m395', 'Firebox M395', 4)
def watchguard_m695(): return _watchguard('watchguard-m695', 'Firebox M695', 8, 2)


def barracuda_f400c():
    rj, sfp, sfpp = _grid(8, -105, rows=1, pitch=14.5), _grid(4, 30, rows=1, pitch=16), _grid(2, 98, rows=1, pitch=18)
    extras = [('console', -202, 8.2, 'CON', 15.6), ('usb', -184, 8.2, 'USB', 15.6),
              ('usb', -167, 8.2, 'USB', 15.6)] + _led_row(-202, -8.2, ('PWR', 'STAT'), -15, pitch=10, lit=2)
    return _firewall('barracuda-f400c', 'barracuda', 440, 44, 440, 'CloudGen F400C',
                     [('rj45', rj, 1), ('sfp', sfp, 9), ('sfp28', sfpp, 1)], extras, rear_inlets=1)


def hillstone_a2600():
    rj = _grid(8, -32, rows=1, pitch=15.5)
    extras = [('usb', -202, 8.2, 'USB', 15.6), ('usb', -185, 8.2, 'USB', 15.6),
              ('console', -168, 8.2, 'CON', 15.6), ('rj45', -148, 8.2, 'MGT', 15.6)]
    extras += _led_row(-202, -8.2, ('PWR', 'SYS', 'ALM'), -15, pitch=10, lit=2)
    return _firewall('hillstone-a2600', 'hillstone', 436, 44, 320, 'SG-6000-A2600-IN',
                     [('rj45', rj, 1)], extras, rear_inlets=2)


def stormshield_sn2200():
    rj = [(-150, 0), (-132, 0)]
    extras = [('usb', -190, 8.2, 'USB', 15.6), ('usb', -173, 8.2, 'USB', 15.6)]
    extras += _led_row(-190, -8.2, ('PWR', 'STAT'), -15, pitch=10, lit=2)
    bays = [('pim', -45 + 72 * i, 0, 62, 32, f'NETWORK MODULE {i + 1}') for i in range(3)]
    return _firewall('stormshield-sn2200', 'stormshield', 443, 44.45, 610, 'SN-L-Series 2200',
                     [('rj45', rj, 1)], extras, bays=bays, rear_inlets=2)


def netgate_8200():
    sfpp, sfp, rj = _grid(2, -118, rows=1, pitch=18), _grid(2, -76, rows=1, pitch=18), _grid(4, -24, rows=1, pitch=15)
    extras = [('console', -202, 8.2, 'CONSOLE', 15.6), ('usb', 50, 8.2, 'USB', 15.6),
              ('usb', 68, 8.2, 'USB', 15.6), ('led-blue', -202, -8.2, 'STATUS', -15), ('dc', 90, 8.2, '12V DC', 15.6)]
    sku = _firewall('netgate-8200', 'netgate', 437, 44.45, 254, '8200 MAX',
                    [('sfp28', sfpp, 1), ('sfp', sfp, 1), ('rj45', rj, 1)], extras, rear_inlets=0)
    sku['front_access'] = 'the 12 V inlet and the fan intake are on the port side (Netgate 8200 manual, input and output ports)'
    return sku


# ---------------------------------------------------------------------------
# R5a rollout: white-box/DC, optical transport, and wireless/radio hardware.
# Exact connector offsets are authored where the source only verifies inventory.
# ---------------------------------------------------------------------------
def _r5_rack(prefix, skin, W, H, L, model, groups, extras=(), psus=0, fans=0,
             rear_parts=(), bays=(), module_slots=()):
    sku = _rack(prefix, skin, W, H, L, model, groups, strip=True,
                extras=extras, bays=bays)
    sku['screws'] = False
    sku['anchors'] = _anchors(*[(kind, points) for kind, points, _ in groups])
    sku['rear'] = [('vents', -W / 2 + 12, -H / 2 + 5, W / 2 - 12, H / 2 - 5, 7, 3.2, 'slot')]
    sku['rear_parts'] = list(rear_parts)
    if psus:
        psu_x = [-W / 2 + 43 + i * 76 for i in range(psus)]
        sku['rear_frus'] = {'psu': psu_x}
        sku['psu_wh'] = (68, min(50, H - 10))
    if fans:
        fan_x = [W / 2 - 22 - i * 42 for i in range(fans)]
        sku.setdefault('rear_frus', {})['fan'] = fan_x
        sku['fan_wh'] = (36, min(50, H - 10))
    if module_slots:
        sku['module_slots'] = module_slots
        sku['module_base'] = (module_slots[0][3], module_slots[0][4])
    return sku


def edgecore_as7726():
    q = _grid(32, -165, pitch=18.6)
    mgmt = [(151, 8.2)]
    sfp = [(171, 8.2), (171, -8.2)]
    extras = [('usb', 193, 8.2, 'USB', 15.5), ('console', 211, 8.2, 'CON', 15.5)]
    return _r5_rack('edgecore-as7726', 'edgecore', 438.4, 43.5, 515, 'AS7726-32X',
                    [('qsfp', q, 1), ('rj45', mgmt, 1), ('sfp', sfp, 1)], extras, 2, 6)


def netberg_aurora615():
    sfp, qsfp = _grid(48, -206, pitch=13.9), _grid(8, 137, pitch=18.4)
    extras = [('rj45', 207, 8.2, 'MGMT', 15.5), ('console', 207, -8.2, 'CON', -15)]
    return _r5_rack('netberg-aurora615', 'netberg', 440, 44, 470, 'Aurora 615',
                    [('sfp28', sfp, 1), ('qsfp', qsfp, 49)], extras, 2, 4)


def netberg_aurora830():
    q = _grid(32, -165, pitch=18.5)
    sfp = [(151, 8.2), (151, -8.2), (169, 8.2), (169, -8.2)]
    mgmt = [(192, 8.2), (210, 8.2)]
    return _r5_rack('netberg-aurora830', 'netberg', 440, 44, 650, 'Aurora 830',
                    [('qsfpdd', q, 1), ('sfp', sfp, 1), ('rj45', mgmt, 1)],
                    [('console', 201, -8.2, 'CON', -15)], 2, 6)


def ufispace_s9600():
    # 2RU, 436 x 609.6 x 87.7 mm. Hardware Installation Guide Figure 8 is flat and
    # labelled: scale_factor=0.1269 mm/px (436 mm / 3435 px). Ports 0-63 occupy the
    # four labelled rows; 64-71 are two columns, upper port before lower in each.
    cols = (1023.5 + 123.0 * i for i in range(16))
    xs = [round((x - 2336.5) * (436 / 3435), 1) for x in cols]
    rows = (20.4, 7.0, -7.4, -20.8)
    sfp = [(x, z) for z in rows for x in xs]
    qcols = [round((x - 2336.5) * (436 / 3435), 1) for x in (3030, 3212)]
    qsfp = [(x, z) for z in (17.0, 5.7, -5.7, -17.0) for x in qcols]
    extras = [('rj45', -203, 14, 'MGT', 24), ('console', -203, 0, 'CON', 9),
              ('usb', -203, -14, 'USB', -22)]
    sku = _r5_rack('ufispace-s9600', 'ufispace', 436, 87.7, 609.6, 'S9600-72XC',
                   [('sfp28', sfp, 1), ('qsfp', qsfp, 65)], extras, 0, 0)
    h = Hooks().run('front', 'sfp28', 'sfp28', 1, sfp, [str(i) for i in range(64)], 'sfp')
    h.run('front', 'qsfp', 'qsfp', 65, qsfp, [str(i) for i in range(64, 72)], 'sfp', cage='qsfp28')
    psu = [(156.0, 23.0), (156.0, -23.0)]
    fans = [-125.0, -50.0, 25.0, 100.0]
    return _hooked(sku | {
        'rear_frus': {'psu': psu, 'fan': fans}, 'psu_wh': (51, 40), 'fan_wh': (81, 82),
        'bay_depth': 14, 'rear_parts': [('fan', x, 0) for x in fans],
        'rear': [('text', 156, 38, 'PSU 1-2', 1.3, 'c', 'ink')]
                + [('text', x, 38, f'FAN {i + 1}', 1.3, 'c', 'ink') for i, x in enumerate(fans)]}, h)


def nvidia_sn5600():
    osfp = [(x, z) for z in (29, 10, -10, -29) for x in (-174 + 22.2 * i for i in range(16))]
    return _r5_rack('nvidia-sn5600', 'nvidia', 438, 88, 720, 'Spectrum-4 SN5600',
                    [('qsfpdd', osfp, 1), ('sfp28', [(204, 0)], 65)],
                    [('console', 181, 0, 'CON', -9)], 2, 4)


def ciena_6500():
    points = [(x, z) for z in (210, 70, -70, -210) for x in (-150, -50, 50, 150)][:14]
    slots = [(str(i + 1), x, z, 86, 120) for i, (x, z) in enumerate(points)]
    sku = _r5_rack('ciena-6500', 'ciena', 443, 577, 280, '6500 D14 / S14', [],
                   module_slots=slots)
    # Representative authored default card faces. The pack verifies a total of
    # 20 QSFP-class client/line ports, but not their exact slot distribution.
    sku['card_faces'] = {
        '1': ('CLIENT 100G', [('mpo', 8)]), '2': ('CLIENT 400G', [('mpo', 4)]), '3': ('LINE', [('mpo', 8)]),
        '13': ('CTRL', [('rj45', 2)]),
    }
    sku['rear_parts'] = [('term', x, -270, 2) for x in (-60, 60)]  # redundant DC feeds (V); places UNVERIFIED
    for slot_id, (label, _ports) in sku['card_faces'].items():
        _sid, x, z, _w, h = next(slot for slot in slots if slot[0] == slot_id)
        sku['front'].append(('text', x, z + h / 2 - 8, label, 2.2, 'c', 'ink'))
    return sku


def smartoptics_dcpm():
    client = _grid(8, -120, rows=1, pitch=17, z=0)
    sku = _r5_rack('smartoptics-dcpm', 'smartoptics', 440, 44.45, 510, 'DCP-M8',
                    [('sfp', client, 1), ('sfp', [(35, 0)], 9)],
                    [('led-green', -202, 8.2, 'PWR', 15), ('led-off', -202, -8.2, 'ALM', -15)], 2, 1,
                    rear_parts=[('rj45', x, 0) for x in (95, 115, 135, 155)])
    sku['factory_card_regions'] = [(-60.5, 0, 146, 31, 'CLIENT LC'), (35, 0, 28, 31, 'LINE LC')]
    sku['front'] += [('text', x, z - h / 2 - 2.6, label, 1.4, 'c', 'ink_dim') for x, z, _w, h, label in sku['factory_card_regions']]
    return sku


def padtec_combiner():
    client = _grid(8, -120, rows=1, pitch=17, z=0)
    sku = _r5_rack('padtec-combiner', 'padtec', 440, 44.45, 242.4, 'Combiner 10G ODU-XC',
                    [('sfp', client, 1), ('sfp', [(35, 0), (55, 0)], 1),
                     ('rj45', [(95, 0), (115, 0)], 1)],
                    [('led-green', -202, 8.2, 'POWER', 15)], rear_parts=[('term', 150, 0, 2)])  # DC terminal at the rear (V); its place UNVERIFIED
    sku['factory_card_regions'] = [(-60.5, 0, 146, 31, 'ODU LC'), (45, 0, 48, 31, 'LINE LC')]
    sku['front'] += [('text', x, z - h / 2 - 2.6, label, 1.4, 'c', 'ink_dim') for x, z, _w, h, label in sku['factory_card_regions']]
    return sku


def ekinops_c200hc():
    # Front of the C200HC on Ekinops' chassis data sheet (02ds-ekinops360_chassis, page 2), scale 442 mm / 600 px: two columns of half-width
    # rows, terminals of feeds A and B in the bottom row at the left, the management card at the right, the fan unit beside them.
    rows, h = (29.0, 9.7, -9.7, -29.0), 18.4
    slots = [('card', x, z, w, h, '') for x, w in ((-127, 170), (46, 168)) for z in rows[:3]]
    bays = [('card', 46, rows[3], 168, h, ''), *slots, ('card', -127, rows[3], 170, h, ''), ('card', 164, 0, 62, 77, '')]
    sku = _r5_rack('ekinops-c200hc', 'ekinops', 442, 87, 269, 'EKINOPS360 C200HC', [], bays=bays)
    sku['bay_faces'] = [(0, 'PM_MNGT4', [('rj45', 3), ('usb', 1)]), (1, 'PM', [('lc', 3)]), (7, 'PWR A / B', [('dc', 2)]), (8, 'FAN', [('fan', 1)])]
    sku['front'] = [i for i in sku['front'] if i[0] == 'logo'] + [('text', 204, 0, 'C200HC', 1.2, 'c', 'ink')]
    sku['bay_swatch'] = 'ear-white'
    sku['front_access'] = 'fan unit, feeds and cards are on the front (data sheet photograph)'
    return sku


def fujitsu_t310():
    client = _grid(20, -120, pitch=15.2)
    sku = _r5_rack('fujitsu-t310', 'fujitsu', 483, 44.4, 450, '1FINITY T310',
                    [('sfp', client, 1), ('qsfp', [(65, 8.2), (65, -8.2)], 1),
                     ('sfp', [(100, 8.2), (100, -8.2)], 1), ('rj45', [(130, 0)], 1)],
                    [('led-green', 150, 8.2, 'PWR', 15), ('led-off', 150, -8.2, 'ALM', -15)],
                    rear_parts=[('term', 160, 0, 2), ('term', 205, 0, 2)])  # dual -48 V feed (V); places UNVERIFIED
    return sku


def adtran_fsp3000():
    sku = _r5_rack('adtran-fsp3000', 'adtran', 430, 44.45, 540, 'FSP 3000 CloudConnect SH1R',
                    [('qsfp', _grid(6, -45, rows=1, pitch=20, z=0), 1),
                     ('rj45', [(86, 8.2), (86, -8.2)], 1)], psus=2, fans=1)
    sku['factory_card_regions'] = [(5, 0, 132, 31, 'OTN MPO')]
    return sku


SKINS['adtran-sdx'] = SKINS['adtran'] | {'shell': (66, 64, 55), 'face': (76, 74, 64), 'rear': (72, 70, 61), 'top': (76, 74, 64),  # olive grey, from the data sheet's cover
                                         'ink': (240, 242, 240), 'ink_dim': (186, 188, 180), 'ear': 'ear-black'}


def adtran_sdx6320():
    # 1.5RU, 225 x 387 x 66 mm (Adtran SDX 6000 data sheet, table). Zones read on its cover photograph: alarm and power terminals, craft
    # ports at the left, two rows of eight PON cages, uplinks below them; air goes from side to side. Offsets are proportional.
    xs = [-62 + 17 * i + 10 * (i // 2) for i in range(8)]
    pon = [(x, z) for x in xs for z in (20.0, 7.0)]
    extras = [('term12', -160, 16, 'ALARM', 26), ('rj45', -120, 16, 'CRAFT', 24), ('rj45', -106, 16, '', 0), ('sma', -86, 16, 'GPS', 28),
              ('term4', -160, -14, '-48V A B', -23), ('rj45', -120, -14, 'MGMT', -22), ('rj45', -106, -14, '', 0), ('usb', -88, -14, 'USB', -20),
              ('led-green', -176, 27, 'PWR', 29.5), ('led-off', -168, 27, 'ALM', 29.5)]
    sku = _r5_rack('adtran-sdx6320', 'adtran-sdx', 387, 66, 225, 'SDX 6320',
                   [('sfp', pon, 1), ('qsfp', [(30, -17), (52, -17), (76, -17), (98, -17)], 1), ('sfp', [(-62, -17), (-45, -17), (-18, -17), (-1, -17)], 1)],
                   extras)
    sku['front'] = [i for i in sku['front'] if i[0] != 'logo' and (i[0] != 'text' or i[1] < 120)] + [('logo', 'adtran', 125, 10, 7.0), ('text', 125, -4, 'SDX 6320', 3.0, 'l', 'ink')]
    sku['front_access'] = 'feeds, alarms and ports are on the front, the fans blow sideways (data sheet photograph)'
    return sku


def ceragon_ip50gp():
    return _r5_rack('ceragon-ip50gp', 'ceragon', 440, 44, 250, 'IP-50GP',
                    [('sfp28', _grid(2, -145, rows=1, pitch=18), 1),
                     ('sfp', _grid(6, -82, rows=1, pitch=17), 1),
                     ('sfp', _grid(4, 45, rows=1, pitch=18), 1)],
                    [('rj45', 146, 0, 'MGMT', 9), ('led-green', -196, 7, 'PWR', 13), ('led-green', -186, 7, 'SYS', 13),
                     ('led-off', -176, 7, 'ALM', 13)], rear_parts=[('dcplug', -120, 0), ('dcplug', 120, 0)]) | {  # dual DC feed (V), pluggable as on the other IP-50 units; places UNVERIFIED
        'vent_geo': [('slot', -186, -9, 30, 10, 3)]}  # RC4 round 3: LED / intake cues (positions authored)


def _outdoor(prefix, skin, W, H, L, model, groups, coax=()):
    brand = {'logo': (-W / 2 + min(22, W * .16), H / 2 - min(18, H * .12), min(7, H * .06)),
             'title': (W / 2 - min(18, W * .12), H / 2 - min(18, H * .12), min(3.5, H * .025), 'r'),
             'line': None}
    sku = _rack(prefix, skin, W, H, L, model, groups, brand=brand, strip=True)
    sku.update({'ap': True, 'outdoor': True, 'chamfer': min(28, W * .09), 'ears': False,
                'anchors': _anchors(*[(kind, points) for kind, points, _ in groups]),
                'rear': [], 'screws': False, 'coax': list(coax)})
    return sku


def radwin_jet_duo():
    return _outdoor('radwin-jet-duo', 'radwin', 300, 500, 160, 'JET DUO 5 GHz',
                    [('rj45', [(-14, -214)], 1), ('sfp', [(14, -214)], 1)],
                    [(-74, -214), (74, -214)])


def tarana_g2():
    return _outdoor('tarana-g2', 'tarana', 621.9, 482.1, 153.3, 'G2 Base Node',
                    [('sfp', [(-54, -207), (-18, -207)], 1),
                     ('rj45', [(18, -207), (54, -207)], 1)],
                    [(-145, -207), (145, -207)])


def mimosa_b6x():
    return _outdoor('mimosa-b6x', 'mimosa', 167, 290, 89, 'B6x Backhaul',
                    [('sfp', [(-26, -122), (0, -122)], 1), ('rj45', [(26, -122)], 1)],
                    [(-54, -122), (54, -122)])


def cambium_xv3():
    brand = {'logo': (-92, 8, 5.2), 'title': (-92, -3.5, 2.5, 'l'), 'line': None}
    return _ap('cambium-xv3', 'cambium', 235, 42, 235, 'XV3-8', [(-12, 0), (12, 0)], brand,
               [('usb', 35, 0, 'USB 3', 8)], chamfer=52) | {  # product picture: corners of about 52 mm, the light bar 30 mm from the far edge, the round mark in the middle
                   'ap_profile': _dome(42, 13, crown=.45, full=.9, back=.90, power=5), 'ap_marks': [(0, 87, 1.6, 26, 'led-blue')],
                   'round_logo': (0, 0, 60, 14), 'top': [], 'underside': ('dc', 'usb')}


# ---------------------------------------------------------------------------
# R5b rollout: exact-envelope ONU/ONT, RAN and wireless AP devices. Askey and
# Parallel Wireless remain on the procedural fallback; Ericsson Baseband 6648
# moved to an exact 2024 manufacturer-authored envelope in the follow-on slice.
# ---------------------------------------------------------------------------
def _r5b_desktop(prefix, skin, W, H, L, model, groups, extras=(), chamfer=6):
    brand = {'logo': (-W / 2 + min(18, W * .14), H / 2 - min(8, H * .22), min(5, H * .16)),
             'title': (W / 2 - min(12, W * .10), H / 2 - min(8, H * .22), min(2.6, H * .08), 'r'),
             'line': None}
    sku = _rack(prefix, skin, W, H, L, model, groups, brand=brand, extras=extras, strip=True)
    sku.update({'ap': True, 'chamfer': chamfer, 'ears': False, 'rear': [], 'screws': False})
    return sku


def _r5b_round_ap(prefix, skin, diameter, height, model, port_count):
    brand = {'logo': (0, 0, min(9, diameter * .045)), 'title': (0, 0, 1, 'l'), 'line': None}
    return _ap(prefix, skin, diameter, height, diameter, model,
               _grid(port_count, -(port_count - 1) * 10, pitch=20, rows=1), brand) | {
        'round': True, 'round_logo': (0, 0, diameter * .34, max(10, diameter * .07)),
        'top': [], 'ap_profile': _dome(height, height * .25), 'ap_rings': [(.42, 2.2, 'led-blue')],
    }


def _r5b_square_ap(prefix, skin, width, height, model, port_count, chamfer=24):
    brand = {'logo': (-width * .25, 0, min(8, width * .035)), 'title': (0, 0, 1, 'l'), 'line': None}
    return _ap(prefix, skin, width, height, width, model,
               _grid(port_count, -(port_count - 1) * 10, pitch=20, rows=1), brand,
               chamfer=max(chamfer, width * .2)) | {  # no side view at hand: dome and corners are authored after the family (UNVERIFIED)
        'ap_profile': _dome(height, height * .3, crown=.45, full=.9, back=.90, power=5), 'ap_marks': [(0, -width * .36, 4, 4, 'led-green')],
        'round_logo': (0, 0, width * .3, width * .1), 'top': []}


def fiberhome_an5506():
    sku = _r5b_desktop('fiberhome-an5506', 'fiberhome', 112, 27.5, 112, 'AN5506-01-A',
                       [('sc', [(-18, -4)], 1), ('rj45', [(18, -4)], 1)])  # pack: 1 GPON (SC/APC) + 1 GE, not an SFP cage
    h = Hooks().run('front', 'sc-apc', 'gpon', 1, [(-18, -4)], ['pon0'])
    h.run('front', 'rj45', 'eth', 2, [(18, -4)], ['lan0'], leds='rj45')
    return _hooked(sku, h, top_slots=(8, 0.62))


def skyworth_gn630v():
    ports = {'sfp': [(-58, -5)], 'rj45': _grid(4, -24, pitch=18, rows=1, z=-5),
             'voice': [(58, -5), (76, -5)]}
    leds = _led_row(-82, -5, ('PWR', 'PON', 'LOS', 'NET', 'L1', 'L2', 'L3', 'L4', '2G', '5G', 'WPS'),
                    -12.5, pitch=15, lit=4)
    sku = _r5b_desktop('skyworth-gn630v', 'skyworth', 210, 35, 150, 'GN630V', [], leds)
    return sku | {
        'rear_ports': ports,
        'top_antennas': [(-78, 37, 60), (-26, 37, 60), (26, 37, 60), (78, 37, 60)],
        'rear_parts': [('dc', 94, -5), ('switch', 94, 8)],
    }


def glcom_x822u():
    ports = {'sfp': [(-58, -4)], 'rj45': _grid(4, -26, pitch=18, rows=1, z=-4),
             'voice': [(56, -4)]}
    sku = _r5b_desktop('glcom-x822u', 'glcom', 205, 30, 155, 'GL-X822U-MTK', [],
                       _led_row(-64, -4, ('PWR', 'PON', 'LOS', 'LAN'), -11, pitch=18, lit=2))
    h = Hooks().run('rear', 'sfp', 'gpon', 1, ports['sfp'], ['pon0'])   # RC4 round 3: pack-order hooks, top vents
    h.run('rear', 'rj45', 'eth', 2, ports['rj45'], [f'lan{i}' for i in range(1, 5)], leds='rj45')
    h.port('top', 'radio', 'wifi', 6, 0, 0, 'wlan1', virtual=True)
    h.run('rear', 'rj11', 'voice', 7, ports['voice'], ['fxs0'])
    return _hooked(sku, h, top_slots=(14, .5)) | {'rear_ports': ports, 'rear_parts': [('usb', 76, 5), ('usb', 92, 5), ('dc', 84, -7)]}


def comtrend_grg4361():
    ports = {'sfp': [(-40, -7)], 'rj45': [(0, -7)], 'voice': [(34, -7)]}
    sku = _r5b_desktop('comtrend-grg4361', 'comtrend', 148, 46, 98, 'GRG-4361', [],
                       _led_row(-42, -7, ('PWR', 'GPON', '10G', 'PHONE'), -16, pitch=22, lit=2))
    h = Hooks().run('rear', 'sfp', 'gpon', 1, ports['sfp'], ['pon0'])
    h.run('rear', 'rj45', 'eth', 2, ports['rj45'], ['lan0'], leds='rj45')
    h.run('rear', 'rj11', 'voice', 3, ports['voice'], ['fxs0'])
    return _hooked(sku, h, top_slots=(12, 0.55)) | {
        'rear_ports': ports,
        'rear_parts': [('reset', 55, -7), ('dc', 66, 7)],
        'top': [('vents', -58, -35, 58, 35, 7, 3.2, 'slot')],
    }


def hitron_nova2208():
    eth = _grid(9, -76, pitch=18, rows=2, z=6.6)
    voice = _grid(8, 20, pitch=17, rows=2, z=6.6)
    sku = _r5b_desktop('hitron-nova2208', 'hitron', 250, 44.5, 300, 'NOVA2208', [], chamfer=3)
    return sku | {
        'rear_ports': {'sfp': [(-108, 3)], 'rj45': eth, 'voice': voice},
        'rear_parts': [('iec', 106, 5), ('switch', 106, -12)],
        'rear': [('text', -108, 15, 'OPTICAL', 1.2, 'c', 'ink'),
                 ('text', -40, 17, '10G / 2.5G LAN', 1.2, 'c', 'ink'),
                 ('text', 48, 17, 'FXS 1-8', 1.2, 'c', 'ink'),
                 ('text', 106, 17, 'AC IN', 1.2, 'c', 'ink')],
    }


def actiontec_xg99m():
    ports = {'sfp': [(-55, -5)], 'rj45': [(-15, -5), (8, -5)],
             'voice': [(45, -5), (64, -5)]}
    sku = _r5b_desktop('actiontec-xg99m', 'actiontec', 208, 35, 150, 'XG-99M', [],
                       _led_row(-62, -5, ('PWR', 'PON', '10G', 'MOCA'), -12.5, pitch=22, lit=3))
    h = Hooks().run('rear', 'sfp', 'gpon', 1, ports['sfp'], ['pon0'])   # RC4 round 3: pack-order hooks, top vents
    h.run('rear', 'rj45', 'eth', 2, ports['rj45'], ['eth10g', 'eth1g'], leds='rj45')
    h.run('rear', 'rj11', 'voice', 4, ports['voice'], ['fxs1', 'fxs2'])
    return _hooked(sku, h, top_slots=(14, .5)) | {
        'rear_ports': ports,
        'rear_parts': [('coax', 86, 5), ('dc', 86, -7), ('reset', 98, -7)],
    }


def vantiva_fxa530z():
    ports = {'sfp': [(-28, -6)], 'rj45': [(18, -6)]}
    sku = _r5b_desktop('vantiva-fxa530z', 'vantiva', 148, 40.75, 105, 'FXA530Z', [],
                       _led_row(-28, -6, ('PWR', 'PON', '10G'), -15, pitch=22, lit=2))
    h = Hooks().run('rear', 'sfp', 'gpon', 1, ports['sfp'], ['pon0'])
    h.run('rear', 'rj45', 'eth', 2, ports['rj45'], ['eth0'], leds='rj45')
    return _hooked(sku, h, top_slots=(12, 0.55)) | {'rear_ports': ports, 'rear_parts': [('dc', 55, -6)]}


def humax_bgw320():
    ports = {'sfp': [(-62, -58)], 'rj45': _grid(5, -35, pitch=22, rows=1, z=-58),
             'voice': [(72, -58)]}
    sku = _r5b_desktop('humax-bgw320', 'humax', 200, 188, 100, 'BGW320-500', [],
                       [('led-green', 0, 50, 'STATUS', 40)], chamfer=12)
    # RC4 r4: front status light bar and a ventilation grille band (positions/sizes authored, LED colour as the spec row)
    sku['vent_geo'] = [('slot', 0, -66, 150, 26, 7)]
    sku['light_bar'] = (0, 62, 56, 3.2)
    h = Hooks().run('rear', 'sfp', 'gpon', 1, ports['sfp'], ['pon0'])   # RC4 round 3: pack-order hooks (rj45 walk authored)
    h.run('rear', 'rj45', 'eth', 2, ports['rj45'], ['wan-eth0', 'lan1', 'lan2', 'lan3', 'lan-multigig0'], leds='rj45')
    h.run('rear', 'rj11', 'voice', 7, ports['voice'], ['fxs0'])
    sku = _hooked(sku, h, top_slots=(12, .55))
    sku['front'] += [('line', -78, -48, 78, -48, .55, 'ink_dim'),
                     ('line', -78, 36, 78, 36, .35, 'ink_dim')]
    return sku | {
        'rear_ports': ports,
        'rear_parts': [('usb', 72, -32), ('dc', 72, -12), ('reset', 72, 8)],
        'rear': [('text', -62, -72, 'PON', 1.5, 'c', 'ink'),
                 ('text', 10, -72, 'ETHERNET', 1.5, 'c', 'ink'),
                 ('text', 72, -72, 'PHONE', 1.5, 'c', 'ink')],
    }


def ericsson_baseband_6648():
    # Ericsson-authored 2024 equipment data: 483 x 44 x 352 mm body and
    # 383 mm overall depth with protrusions. Connector coordinates are
    # proportional cues from Figure 9, not mechanical-drawing dimensions.
    tn_sfp = _grid(3, -184, pitch=17, rows=1, z=4)
    radio = _grid(12, -118, pitch=16.2, rows=1, z=4)
    extras = [
        ('dcblock', -224, 9, 'A', 17), ('dcblock', -224, -2, 'B', -10),
        ('rj45', 91, 8, 'TN-E', 17), ('rj45', 109, 8, 'LMT', 17),
        ('rj45n', 127, 8, 'SYNC', 17), ('rj45n', 145, 8, 'ALM 1', 17),
        ('rj45n', 163, 8, 'ALM 2', 17), ('usbc', 181, 8, 'SS', 17),
        ('led-green', 201, 9, 'OP', 17), ('led-off', 211, 9, 'FLT', 17),
        ('led-blue', 221, 9, 'MNT', 17), ('led-off', 231, 9, 'FAN', 17),
    ]
    brand = {'logo': (197, -8, 4.6), 'title': (217, -8, 2.5, 'r'), 'line': None}
    sku = _r5_rack('ericsson-baseband-6648', 'ericsson', 483, 44, 352,
                   'Baseband 6648', [
                       ('qsfp', [(-207, 4)], ('A',)),
                       ('sfp28', tn_sfp, ('B', 'C', 'D')),
                       ('sfp28', radio, ('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M')),
                   ], extras=extras)
    sku['front'] += [
        ('text', -181, 17, 'TN / IDL', 1.3, 'c', 'ink_dim'),
        ('text', -31, 17, 'RADIO INTERFACE', 1.3, 'c', 'ink_dim'),
        ('vents', -205, -19, 172, -12, 4.8, 2.2, 'hex'),
    ]
    sku['rear'] = [
        ('vents', -210, -17, -120, 17, 5.5, 2.8, 'hex'),
        ('vents', -105, -17, -15, 17, 5.5, 2.8, 'hex'),
        ('vents', 15, -17, 105, 17, 5.5, 2.8, 'hex'),
        ('vents', 120, -17, 210, 17, 5.5, 2.8, 'hex'),
        ('text', 0, 0, 'REMOVABLE FAN TRAY', 1.6, 'c', 'ink_dim'),
    ]
    sku.update({
        'ears': False,
        # The left movable power/bracket assembly is the furthest visible
        # front protrusion in the public product view. It constrains the GLB
        # to the exact 383 mm overall depth while the body stays 352 mm.
        'front_protrusions': [(-236, 0, 10, 31, 30, 'drive-handle')],
        'screws': False,
    })
    return sku


def cisco_n93180yc_fx3():
    # Hardware Installation Guide front drawing (715 x 164 px): the 439 mm
    # body spans x=4..700 px => scale_factor=0.6307 mm/px. Twenty-four
    # SFP28 columns use two rows, and three QSFP28 columns use two rows.
    cols = [40.5 + 22.5 * i for i in range(12)] + [318.0 + 23.0 * i for i in range(12)]
    xs = [round((x - 352.0) * (439 / 696), 1) for x in cols]
    sfp = _two_row(xs)
    qsfp = _two_row([round((x - 352.0) * (439 / 696), 1) for x in (599, 635, 671)])
    extras = [('led-green', -211, 8.2, '', 0), ('led-off', -211, -8.2, '', 0)]
    sku = _r5_rack('cisco-n93180yc-fx3', 'cisco', 439, 44, 496, 'N9K-C93180YC-FX3',
                   [('sfp28', sfp, 1), ('qsfp', qsfp, 49)], extras, 2, 4) | {
        'rear_ports': {'rj45': [(-45, 0), (-20, 0)]}, 'bay_depth': 14,
        'rear_frus': {'psu': [-176.5, -100.5], 'fan': [71.5, 113.5, 155.5, 197.5]},  # fan 1 is the left-most (Cisco overview)
        'rear': [('text', -176.5, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', -100.5, 19.4, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', -45, 11, 'MGMT', 1.3, 'c', 'ink'), ('text', -20, 11, 'CON', 1.3, 'c', 'ink')]
                + [('text', 71.5 + 42 * i, 19.4, f'FAN {i + 1}', 1.3, 'c', 'ink') for i in range(4)]}
    h = Hooks().run('front', 'sfp28', 'sfp28', 1, sfp,
                    [f'Ethernet1/{i}' for i in range(1, 49)], 'sfp', cage='sfp28')
    h.run('front', 'qsfp', 'qsfp', 49, qsfp,
          [f'Ethernet1/{i}' for i in range(49, 55)], 'sfp', cage='qsfp28')
    h.port('rear', 'rj45', 'eth', 55, -45, 0, 'mgmt0', 'rj45', role='mgmt')
    h.led('front', 'led_sys_status', -211, 15.0, 1.8, 1.8, palette='led-green')
    sku['atlas_w'] = 4096
    return _hooked(sku, h)


def cisco_n9364d_gx2a():
    # 2RU, 439.4 x 87.6 x 756.5 mm (data sheet). Hardware Installation Guide port-side drawing (719 x 243 px): the body spans 701 px
    # => 0.631 mm/px. Two blocks of 16 QSFP-DD columns, odd port above even (1/2 ... 31/32, then 33/34 ... 63/64). Rear drawing:
    # fan 1 (left) to 4, supply 1 above supply 2 at the right.
    xs = [round(-156.8 + 23.69 * i, 1) for i in range(16)]
    q = [(x, z) for block in ((28.1, 12.3), (-12.3, -26.8)) for x in xs for z in block]
    extras = [('console', -179, 28.1, '', 0), ('usb', -198, -25, 'USB', -36), ('led-green', -202, 27, 'STS', 31), ('led-off', -194, 27, 'ENV', 31)]
    psu, fans = [(168.5, 21.3), (168.5, -21.9)], [-173.5, -90.8, -8.1, 74.6]
    sku = _r5_rack('cisco-n9364d-gx2a', 'cisco', 439.4, 87.6, 756.5, 'N9K-C9364D-GX2A',
                   [('qsfpdd', q, 1), ('sfp', [(-179, -12.3), (-179, -26.8)], 65), ('rj45', [(-179, 12.6)], ['MGMT'])], extras) | {
        'rear_frus': {'psu': psu, 'fan': fans}, 'psu_wh': (87, 41), 'fan_wh': (81, 80), 'bay_depth': 14,
        'rear': [('text', x, 41.6, f'FAN {i + 1}', 1.3, 'c', 'ink') for i, x in enumerate(fans)] + [('text', 168.5, 42.4, 'PSU 1-2', 1.1, 'c', 'ink')]}
    h = Hooks().run('front', 'qsfpdd', 'qsfp', 1, q, [f'Ethernet1/{i}' for i in range(1, 65)], 'sfp', cage='qsfp-dd')
    h.run('front', 'sfp', 'sfp+', 65, [(-179, -12.3), (-179, -26.8)], ['Ethernet1/65', 'Ethernet1/66'], 'sfp', cage='sfp+')
    h.port('front', 'rj45', 'eth', 67, -179, 12.6, 'mgmt0', 'rj45', role='mgmt')
    h.led('front', 'led_sys_status', -202, 27, 1.8, 1.8, palette='led-green')
    sku['atlas_w'] = 4096
    return _hooked(sku, h)


def nvidia_dgx_h100():
    # 8U, 356 x 482.3 x 897.1 mm; the body between the ears is 451 mm wide. Places measured on the rear panel (2624 px wide, 0.299 mm/px) and port
    # view pictures of the DGX H100/H200 User Guide: GPU tray above, motherboard tray, six supplies side by side below.
    # An OSFP cage carries two 400 Gb/s ports, one per ConnectX-7: two hooks in each cage. Supply order left to right is UNVERIFIED.
    W, H, L = 451, 356, 897.1
    osfp, cx = [(-39.1, -80), (-13.5, -80), (14.6, -80), (38.6, -80)], [(-77.4, 1, ((-139.7, 1), (-162.7, 2))), (-77.4, 2, ((128.0, 1), (105.5, 2))), (-56.5, 3, ((-139.7, 1), (-162.7, 2)))]
    psu = [(round(-183.4 + 72.44 * i, 1), -153.5) for i in range(6)]
    h, n = Hooks(), 1
    for c, (x, z) in enumerate(osfp):
        for p, dx in ((1, -4.5), (2, 4.5)):
            h.port('rear', 'qsfpdd', 'qsfp', n, x + dx, z, f'OSFP{c + 1}P{p}', None, cage='osfp', role='compute')
            n += 1
    for z, slot, pair in cx:
        for x, p in pair:
            h.port('rear', 'qsfp', 'qsfp', n, x, z, f'Slot{slot}P{p}', 'sfp', role='data-nic', cage='qsfp112' if slot < 3 else 'qsfp28')
            n += 1
    h.port('rear', 'rj45', 'eth', n, -29.9, -112, 'eno3', 'rj45', role='host')
    h.port('rear', 'rj45', 'eth', n + 1, -51.3, -112, 'bmc', 'rj45', role='mgmt')
    h.btn('front', 'btn_power', 231.5, 98.0).btn('front', 'btn_id', 231.5, 77.5).led('front', 'led_sys_status', 231.5, 98.0, 2.4, 2.4, palette='led-green')
    parts = [('qsfpdd', x, z) for x, z in osfp] + [('qsfp', x, z) for z, _s, pair in cx for x, _p in pair] + [('rj45', -51.3, -112), ('rj45', -29.9, -112), ('vga', -109.6, -114), ('usb', -164, -114), ('usb', -143, -114), ('vga', 133.6, -114), ('slot', 43, -111, 36, 17)]
    label = lambda x, z, t, s=2.0: ('text', x, z, t, s, 'c', 'ink')  # noqa: E731
    rear = [('vents', -213, -28, 213, 170, 6.6, 5.2, 'hex'), _frame(-219, -34, 219, 175), _frame(-219, -126, 219, -39),
            ('vents', -52, -67, 50, -46, 5, 3.6, 'hex'), ('vents', -122, -84, -84, -50, 6, 3, 'slot'), ('vents', -206, -102, -84, -90, 5, 3.4, 'hex'),
            ('vents', 62, -66, 190, -48, 5, 3.4, 'hex'), ('vents', 62, -102, 190, -90, 5, 3.4, 'hex'),
            label(-51.3, -122, 'BMC'), label(-29.9, -122, 'LAN'), label(-109.6, -123, 'VGA')]
    rear += [label(x, -90, f'OSFP{i + 1}', 1.8) for i, (x, _z) in enumerate(osfp)] + [label(-74, -56.5, 'SLOT 3', 1.8), label(-74, -77.4, 'SLOT 1', 1.8), label(150, -77.4, 'SLOT 2', 1.8)]
    return _hooked({'prefix': 'nvidia-dgx-h100', 'skin': 'nvidia-dgx', 'W': W, 'H': H, 'L': L,
                    'front': [('vents', -128, -170, 213, 170, 6.0, 4.6, 'hex'), ('vents', -213, -170, -207, 170, 6.0, 4.6, 'hex'), ('frame', -204, -166, -133, 163, 1.2, 'ink_dim'),
                              ('logo', 'nvidia-dgx', -196, 128, 13.5)],
                    'rear': rear, 'top': [('text', 0, 0, 'DGX H100', 6, 'c', 'ink_dim')], 'ports': {}, 'extras': [], 'bays': [], 'rear_frus': {'psu': psu}, 'psu_wh': (70, 43.6),
                    'bay_depth': 14, 'rear_parts': parts, 'screws': True}, h)


def nokia_ixr_d3l():
    # 1RU, 438.4 x 43.2 x 515 mm (Nokia 7220 IXR-D data sheet), 2 PSU and 6 fan modules. 32 x QSFP28 + 2 x SFP+ are V;
    # the connector offsets and the management / USB / console positions are authored cues (UNVERIFIED).
    q, sfp = _grid(32, -165, pitch=18.6), [(171, 8.2), (171, -8.2)]
    extras = [('usb', 193, 8.2, 'USB', 15.5), ('console', 211, 8.2, 'CON', 15.5)]
    return _r5_rack('nokia-ixr-d3l', 'nokia', 438.4, 43.2, 515, '7220 IXR-D3L',
                    [('qsfp', q, 1), ('rj45', [(151, 8.2)], 'M'), ('sfp', sfp, 33)], extras, 2, 6)


def nokia_sr1se():
    # 3RU incl. a 1RU integrated power shelf, 444.5 x 133.3 x 677.9 mm (Nokia 7750 SR-s data sheet). 24 fixed QSFP-DD800 cages are V;
    # the PSU / fan counts and layout are not published, so no FRU bay anchors are drawn and the shelf is a plain cue (UNVERIFIED).
    top, low = _grid(12, -176, pitch=32, rows=1, z=36.2), _grid(12, -176, pitch=32, rows=1, z=8.2)
    sku = _r5_rack('nokia-sr1se', 'nokia', 444.5, 133.3, 677.9, '7750 SR-1se', [('qsfpdd', top, 1), ('qsfpdd', low, 13)])
    sku['front'] += [('vents', -190, -64, 190, -26, 6, 3.0, 'slot'),
                     ('text', -186, -22.8, 'INTEGRATED POWER SHELF', 1.5, 'l', 'ink_dim')]
    return sku


def solid_nbiu():
    return _r5_rack('solid-nbiu', 'solid', 482.6, 132.5, 455, 'ALLIANCE nBIU',
                    [('sfp', _grid(16, -165, pitch=19, rows=2, z=18), 1),
                     ('rj45', [(172, 18)], 1)],
                    [('usb', 172, -18, 'USB', -28), ('led-green', 60, 40, 'PWR', 32), ('led-green', 75, 40, 'RUN', 32),
                     ('led-off', 90, 40, 'ALM', 32)], psus=2, fans=2) | {
        'vent_geo': [('slot', 75, -22, 130, 44, 9)]}  # RC4 round 3: LED / intake cues (positions authored)


def benetel_ran650():
    sku = _outdoor('benetel-ran650', 'benetel', 310, 108, 310, 'RAN650', [], [])
    return sku | {
        'rear_ports': {'sfp': [(-14, -34), (14, -34)]},
        'rear_parts': [('coax', x, -34) for x in (-92, -62, 62, 92)] + [('coax', 0, 22)],
        'rear': [('text', 0, 40, 'GPS', 1.6, 'c', 'ink'),
                 ('text', 0, -48, 'FRONTHAUL / RF', 1.6, 'c', 'ink')],
    }


def airspan_airstrand2200():
    sku = _outdoor('airspan-airstrand2200', 'airspan', 180, 203, 500, 'AirStrand 2200', [], [])
    return sku | {
        'strand_mount': True,
        'rear_parts': [('coax', 0, -72)],
        'rear': [('text', 0, -88, 'POWER / DATA', 1.7, 'c', 'ink')],
    }


def samsung_mt6402():
    return _outdoor('samsung-mt6402', 'samsung', 410, 866, 102.9, 'MMU MT6402-48A',
                    [('sfp', _grid(6, -55, pitch=22, rows=1, z=-400), 1)],  # six fronthaul ports in one row at the lower end (two rows put three of them at the top)
                    [(-140, -400), (-110, -400), (110, -400), (140, -400)])


def mavenir_mr44ea():
    sku = _outdoor('mavenir-mr44ea', 'mavenir', 400, 144, 295, 'B12 4T4R MR44EA', [], [])
    return sku | {'front_fins': True,  # RC4 r4: heat-sink fin face instead of a plain radome slab (fin pitch authored)
        'rear_ports': {'sfp28': [(-14, -47), (14, -47)]},
        'rear_parts': [('coax', x, -47) for x in (-112, -78, 78, 112)]
                      + [('aisg', 150, -47), ('alarm', 172, -47), ('dc', -155, -47)],
        'rear': [('text', 0, -62, '10/25G OPTICAL', 1.6, 'c', 'ink'),
                 ('text', 110, -62, 'RF / AISG', 1.6, 'c', 'ink')],
    }


def comba_cws4240():
    sku = _outdoor('comba-cws4240', 'comba', 300, 400, 126, 'CWS-4240-71', [], [])
    return sku | {
        'rear_ports': {'sfp': [(-14, -166), (14, -166)]},
        'rear_parts': [('coax', -88, -166), ('coax', 88, -166), ('coax', 0, -120),
                       ('aisg', 58, -120), ('usb', 92, -120), ('dc', -92, -120)],
        'rear': [('text', 0, -184, 'eCPRI / RF', 1.7, 'c', 'ink'),
                 ('text', 0, -104, 'GPS / AISG / DEBUG', 1.5, 'c', 'ink')],
    }


# `underside`: sockets the maker's sheet lists besides the RJ45s; which way they lie is UNVERIFIED
def grandstream_gwn7660(): return _r5b_round_ap('grandstream-gwn7660', 'grandstream', 180.4, 40.8, 'GWN7660', 2) | {  # product pictures: a straight cone from the seam to a flat front of 2/3 of the width, a round plate in a groove with three lights
    'underside': ('reset',), 'ap_profile': [[(.86, 0), (.965, 15.5), (.985, 17)], [(1, 17.6), (1, 19.4), (.985, 21.5), (.69, 39.2), (.66, 40.6), (.63, 40.8), (.62, 40.8)]],
    'ap_rings': [(.555, 1.4, 'ear-edge')], 'ap_marks': [(49.3 * math.cos(math.radians(a)), 49.3 * math.sin(math.radians(a)), 4, 4, 'led-blue') for a in (90,)]}
def engenius_ecw230(): return _r5b_square_ap('engenius-ecw230', 'engenius', 205, 33.2, 'ECW230', 1) | {'underside': ('dc', 'reset')}
def araknis_an520(): return _r5b_round_ap('araknis-an520', 'araknis', 186.1, 39.5, 'AN-520-AP-I', 2) | {'underside': ('dc',)}
def hikvision_3wap622(): return _r5b_square_ap('hikvision-3wap622', 'hikvision', 220, 39, 'DS-3WAP622E-SI', 1) | {'underside': ('dc',)}
def peplink_ap_one_ax(): return _r5b_square_ap('peplink-ap-one-ax', 'peplink', 205, 32, 'AP One AX', 1) | {'underside': ('dc',)}
def tenda_i27(): return _r5b_round_ap('tenda-i27', 'tenda', 176, 43.5, 'i27', 1) | {  # side view with sizes on the product page: seam 11 of 43.5 mm up, flat front of 0.31 of the width, light ring 0.40
    'underside': ('reset',), 'ap_profile': _dome(43.5, 11, full=.35), 'ap_rings': [(.40, 2.4, 'led-blue')]}



# ---------------------------------------------------------------------------
# IND1 indoor closure batch (FortiGate 700G / 200G, SonicWall NSsp 15700, Celestica DS5000 / ES1500-48, Ericsson Router 6678).
# Envelopes and inventories are pack-verified (V); panel offsets and the order inside a port group are authored (UNVERIFIED).
# ---------------------------------------------------------------------------
def fortinet_fg700g():
    # 1RU, 432 x 342 x 44.45 mm. Front and rear are the vendor datasheet diagram:
    # scale_factor=0.3630 mm/px (432 mm / 1190 px); row centres are +/-7.3 mm.
    wan = _two_row((-114.2,), 7.3)
    lan = _two_row((-99.3, -84.3, -68.9), 7.3)
    sfp = _two_row((-47.1, -31.7, -16.4, -1.0, 20.4, 34.3, 48.9, 63.5), 7.3)
    sfpp = _two_row((84.8, 99.0), 7.3)
    sfp28 = _two_row((128.2, 143.5), 7.3)
    ha_mgmt = (-135.2, 7.3)
    # HA/MGMT jacks were hooked but never drawn: the plate stayed closed over hooks 33/34
    extras = [('rj45', *ha_mgmt, 'HA', 15.7), ('rj45', ha_mgmt[0], -7.3, 'MGMT', -15.7),
              ('rj45n', -157.8, 7.3, 'CONSOLE', 15.7), ('usb', -181.1, 7.3, 'USB', 15.7),
              ('usb', -172.7, 7.3, 'USB', 15.7), ('led-green', -197, -7.3, 'STATUS', -13.6),
              ('led-off', -188, -7.3, 'ALARM', -13.6), ('led-off', -179, -7.3, 'HA', -13.6),
              ('led-green', -170, -7.3, 'POWER', -13.6), ('button', 205, 7.3, '', 15.7)]
    notes = [_divider(-130), _divider(-55), _divider(72), _divider(107),
             ('text', -83, 19.6, '5/2.5G', 1.4, 'c', 'ink_dim'), ('text', 8, 19.6, 'SFP', 1.4, 'c', 'ink_dim'),
             ('text', 92, 19.6, 'SFP+', 1.4, 'c', 'ink_dim'), ('text', 136, 19.6, 'SFP28', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (171, 9.5, 5.6), 'title': (171, -3.5, 3.4, 'l'), 'line': (171, -8.5, 208)}
    fans = [-50 + 46 * i for i in range(5)]
    sku = _rack('fortinet-fg700g', 'fortinet', 432, 44.45, 342, 'FortiGate 700G', [
        ('rj45', wan, ['WAN1', 'WAN2']), ('rj45', lan, [f'LAN{i}' for i in range(1, 7)]),
        ('sfp', sfp, 7), ('sfp', sfpp, 'X'), ('sfp28', sfp28, [f'X{i}' for i in range(5, 9)])],
        brand=brand, extras=extras, notes=notes)
    h = Hooks().run('front', 'rj45', 'eth', 1, wan, ('wan1', 'wan2'), 'rj45')
    h.run('front', 'rj45', 'eth', 3, lan, [f'lan{i}' for i in range(1, 7)], 'rj45')
    h.run('front', 'sfp', 'sfp', 9, sfp, [f'lan-sfp{i}' for i in range(1, 17)], 'sfp')
    h.run('front', 'sfp', 'sfp', 25, sfpp, [f'x-sfpplus-{i}' for i in range(1, 5)], 'sfp', cage='sfp+')
    h.run('front', 'sfp28', 'sfp28', 29, sfp28, [f'x-sfp28-{i}' for i in range(1, 5)], 'sfp')
    h.port('front', 'rj45', 'eth', 33, *ha_mgmt, 'ha', 'rj45', role='ha')
    h.port('front', 'rj45', 'eth', 34, ha_mgmt[0], -7.3, 'mgmt', 'rj45', role='mgmt')
    return _hooked(sku | {
        'screws': False, 'fan_wh': (38, 34), 'fan_r': 14,
        'rear': [('text', -165, 17.6, 'PWR1', 1.5, 'c', 'ink'), ('text', 192, 17.6, 'PWR2', 1.5, 'c', 'ink'),
                 ('vents', -90, -17, -75, 17, 6, 3.0, 'slot')]
                + [('text', x, 19.4, f'FAN{i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)],
        'rear_parts': [('iec', -165, 0), ('iec', 192, 0)] + [('fan', x, 0) for x in fans]}, h)


def fortinet_fg200g():
    # 1RU, 432 x 380 x 44.45 mm. Official quick-start front diagram:
    # scale_factor=0.1202 mm/px (432 mm / 3594 px). Odd-numbered RJ45/SFP
    # ports are on the upper row and even ports directly below.
    zs = (3.7, -8.1)
    rj1 = [(x, z) for x in (-76.1, -62.4, -48.7, -34.9) for z in zs]
    rj2 = [(x, z) for x in (-9.8, 4.3, 18.3, 32.3) for z in zs]
    sfpp = [(x, z) for x in (73.1, 87.8, 101.9, 116.4) for z in zs]
    sfp = [(x, z) for x in (138.7, 153.3) for z in zs]
    extras = [('rj45', -128.5, 3.7, 'HA', -14.1), ('rj45', -128.5, -8.1, 'MGMT', -18.2),
              ('rj45n', -149.5, 3.7, 'CONSOLE', -18.2), ('usb', -141.0, -8.1, 'USB', -18.2),
              ('led-green', -101.0, -8.1, 'POWER', -18.2), ('led-off', -111.0, -8.1, 'ALARM', -18.2),
              ('button', -149.5, -8.1, '', 0)]
    notes = [_divider(-84), _divider(-18), _divider(59), ('text', -55.5, 18.2, '1-8 GE', 1.4, 'c', 'ink_dim'),
             ('text', 11.2, 18.2, '9-16  5/2.5G', 1.4, 'c', 'ink_dim'), ('text', 94.8, 18.2, 'SFP+', 1.4, 'c', 'ink_dim'),
             ('text', 146.0, 18.2, 'SFP', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (-194, 9.5, 5.6), 'title': (-194, -3.5, 3.4, 'l'), 'line': None}
    sku = _rack('fortinet-fg200g', 'fortinet', 432, 44.45, 380, 'FortiGate 200G', [
        ('rj45', rj1 + rj2, 1), ('sfp', sfpp, 'X'), ('sfp', sfp, 17)], brand=brand, extras=extras, notes=notes) | {
        'screws': False,
        'rear': [('text', -170, 17.6, 'PS1', 1.5, 'c', 'ink'), ('text', -110, 17.6, 'PS2', 1.5, 'c', 'ink'),
                 ('vents', -62, -16, 190, 16, 6, 3.0, 'slot')],
        'rear_parts': [('iec', -170, 0), ('iec', -110, 0)]}
    h = Hooks()
    h.run('front', 'rj45', 'eth', 1, rj1, [f'port{i}' for i in range(1, 9)], 'rj45')
    h.run('front', 'rj45', 'eth', 9, rj2, [f'port-mg{i}' for i in range(1, 9)], 'rj45')
    h.run('front', 'sfp', 'sfp+', 17, sfpp, [f'x-sfpplus-{i}' for i in range(1, 9)], 'sfp', cage='sfp+')
    h.run('front', 'sfp', 'sfp', 25, sfp, [f'port-sfp{i}' for i in range(1, 5)], 'sfp')
    h.port('front', 'rj45', 'eth', 29, -128.5, 3.7, 'ha', 'rj45', role='ha')
    h.port('front', 'rj45', 'eth', 30, -128.5, -8.1, 'mgmt', 'rj45', role='mgmt')
    return _hooked(sku, h)


def sonicwall_nssp15700():
    # 2U, 438 x 686 x 88 mm. X0-X15 SFP+, X16-X19 QSFP+, X20-X25 QSFP28, MGMT / console / USB, LCD, four SSD bays (two per blade).
    zs = (16, -16)
    extras = [('rj45', 112, 21, 'MGMT', 28.5), ('rj45n', 112, 0, 'CONSOLE', 7.5), ('usb', 112, -21, 'USB', -13.5),
              ('led-green', 126, 8.2, 'PWR', 3.4), ('led-off', 136, 8.2, 'ALM', 3.4),
              ('led-green', 126, -8.2, 'SYS', -13.6), ('led-off', 136, -8.2, 'MGT', -13.6),
              ('lcm', 158, 10, 'LCD', 21.5)] + [('button', x, -16, '', 0) for x in (146, 154, 162, 170)]
    notes = [_divider(-140, 36), _divider(-12, 36), _divider(36, 36), _divider(103, 36),
             ('text', -61, 33, 'SFP+  X0-X15', 1.4, 'c', 'ink_dim'), ('text', 9.5, 33, 'QSFP+  X16-X19', 1.4, 'c', 'ink_dim'),
             ('text', 65, 33, 'QSFP28  X20-X25', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (180, 12, 5.6), 'title': (180, -1.5, 3.2, 'l'), 'line': (180, -6.5, 212)}
    bays = [('drive', x, z, 24, 32, f'SSD {n}') for n, (x, z) in enumerate(((-198, 22), (-170, 22), (-198, -22), (-170, -22)), 1)]
    fans = [(-185 + 40 * i, z) for z in (21, -21) for i in range(5)]
    return _rack('sonicwall-nssp15700', 'sonicwall', 438, 88, 686, 'NSsp 15700', [
        ('sfp', _rows(16, -125, 15.2, zs), [f'X{i}' for i in range(16)]),
        ('qsfp', _rows(4, 0, 19.0, zs), [f'X{i}' for i in range(16, 20)]),
        ('qsfp', _rows(6, 46, 19.4, zs), [f'X{i}' for i in range(20, 26)])],
        brand=brand, extras=extras, notes=notes, bays=bays) | {
        'screws': False, 'rear_frus': {'psu': [(105, 0), (175, 0)]}, 'psu_wh': (66, 62), 'bay_depth': 14,
        'fan_wh': (36, 38), 'fan_r': 15,
        'rear_parts': [('fan', x, z) for x, z in fans] + [('psu', 105, 0), ('psu', 175, 0),
                                                         ('rj45', 14, 22), ('rj45', 14, 2), ('switch', 46, 22),
                                                         ('switch', 46, 2), ('reset', 14, -20), ('dc', 46, -20)],
        'rear_anchors': [(f'fan_bay_{i}', x, z) for i, (x, z) in enumerate(fans, 1)],
        'rear': [('text', 14, 30, 'AUX MGMT', 1.3, 'c', 'ink'), ('text', 46, 30, 'PWR', 1.3, 'c', 'ink'),
                 ('text', 14, -27, 'ALARM OFF', 1.3, 'c', 'ink'), ('text', 46, -27, 'GND', 1.3, 'c', 'ink'),
                 ('text', 105, 36, 'PSU 1', 1.5, 'c', 'ink'), ('text', 175, 36, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', -105, 41, 'FANS 1-10', 1.5, 'c', 'ink')]}


def celestica_ds5000():
    # 2U, 438.5 x 750 x 87 mm. Installation-guide Figure 1 front (scale_factor
    # 0.1135 mm/px, 438.5 / 3862) labels 1-64 column-major, four ports per
    # vertical group. Figure 2 rear has PSU3/4 left, FAN3/2/1 centre and PSU1/2 right.
    cols = (-140.7, -122.9, -105.2, -87.5, -69.7, -52.0, -34.3, -16.5,
            1.2, 19.0, 36.7, 54.4, 72.2, 89.9, 107.6, 125.4)
    rows = (20.0, 7.0, -7.0, -20.0)
    osfp = [(x, z) for x in cols for z in rows]
    sfp28 = [(144.9, 8.0), (144.9, -8.0)]
    mgmt = (171.0, 0.0)
    extras = [('rj45', *mgmt, 'MGMT', 10.0), ('rj45n', 158, 10, 'CONSOLE', 18.0),
              ('usb', 158, -10, 'USB', -18.0), ('led-green', 163, -20, 'PSU', -27.0),
              ('led-green', 170, -20, 'SYS', -27.0), ('led-off', 177, -20, 'ALM', -27.0),
              ('led-off', 184, -20, 'FAN', -27.0)]
    brand = {'logo': (-140.7, 31.0, 5.0), 'title': (-128, 31.0, 3.0, 'l'), 'line': None}
    sku = _rack('celestica-ds5000', 'celestica', 438.5, 87, 750, 'DS5000', [], brand=brand, extras=extras,
                notes=[('text', 144.9, 22.0, 'SFP28', 1.3, 'c', 'ink_dim')])
    sku['front'] += [('text', x, z + 5.8, str((i % 16) * 4 + i // 16 + 1), 1.25, 'c', 'ink')
                     for i, (x, z) in enumerate(osfp)]
    sku['front'] += [('text', x, z + 6.6, f'S{i + 1}', 1.25, 'c', 'ink') for i, (x, z) in enumerate(sfp28)]
    fans = [-47.3, 20.9, 89.1]
    psus = [(-99.2, 21.0), (-99.2, -21.0), (152.9, 21.0), (152.9, -21.0)]
    h = Hooks().run('front', 'osfp', 'qsfp', 1, osfp, [f'Ethernet{i}' for i in range(1, 65)], 'sfp')
    h.run('front', 'sfp28', 'sfp28', 65, sfp28, ('sfp28-1', 'sfp28-2'), 'sfp')
    h.port('front', 'rj45', 'eth', 67, *mgmt, 'mgmt', 'rj45', role='mgmt')
    return _hooked(sku | {
        'ports': {'osfp': osfp, 'sfp28': sfp28}, 'screws': False,
        'rear_frus': {'psu': psus, 'fan': fans}, 'psu_wh': (60, 36), 'bay_depth': 14, 'fan_wh': (60, 60), 'fan_r': 27,
        'rear_parts': [('fan', x, 0) for x in fans],
        'rear': [('text', x, 35, f'FAN {i + 1}', 1.3, 'c', 'ink') for i, x in enumerate(fans)]
                + [('text', x, 35, label, 1.3, 'c', 'ink') for x, label in ((-99.2, 'PSU 3-4'), (152.9, 'PSU 1-2'))]}, h)


def celestica_es1500():
    # 1RU, 438.2 x 395.6 x 43.4 mm (base R4075-F9015-A1). Hardware-installation guide
    # Figure 5 (48-port front) and Figure 6 (rear): scale_factor=0.1266 mm/px
    # (438.2 mm / 3462 px). Four 12-port banks, then four SFP28 and the combo OOB
    # pair. Rear has two hot-swap supplies and four fixed fans.
    groups = [
        _two_row((-184.8, -172.1, -159.4, -146.8, -134.1, -121.4), 7.0),
        _two_row((-101.3, -88.7, -76.0, -63.2, -50.6, -38.0), 7.0),
        _two_row((-17.8, -5.2, 7.5, 20.2, 32.9, 45.5), 7.0),
        _two_row((65.6, 78.3, 91.0, 103.6, 116.3, 129.0), 7.0),
    ]
    sfp28 = _two_row((146.7, 160.4), 7.0)
    mgmt = (176.6, -7.0)
    combo_sfp = (176.6, 7.0)
    # console/USB-C sit right of the OOB pair (offsets UNVERIFIED): at x=164 they overlapped the SFP28 cages
    extras = [('rj45n', 192, -7.0, 'CONSOLE', -15.0), ('usbc', 192, 7.0, 'USB-C', 15.7),
              ('rj45', *mgmt, 'MGMT', -15.0), ('sfp', *combo_sfp, 'OOB SFP', 15.7),
              ('led-green', 202, 13.0, 'PWR', 8.8), ('led-green', 207, 13.0, 'FAN', 8.8),
              ('led-off', 212, 13.0, 'ALM', 8.8), ('led-green', 217, 13.0, 'STAT', 8.8)]
    notes = [_divider(-110), _divider(-28), _divider(56), ('text', -65, 15.2, '2.5GBASE-T', 1.4, 'c', 'ink_dim'),
             ('text', 153.5, 15.2, 'SFP28', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (-196, 16.2, 5.4), 'title': (-169, 16.2, 3.4, 'l'), 'line': None}
    fans = [-160.0, -103.0, -46.0, 11.0]
    sku = _rack('celestica-es1500', 'celestica', 438.2, 43.4, 395.6, 'ES1500-48', [
        ('rj45', groups[0], 1), ('rj45', groups[1], 13), ('rj45', groups[2], 25),
        ('rj45', groups[3], 37), ('sfp28', sfp28, 49)],
        brand=brand, extras=extras, notes=notes)
    h = Hooks()
    for start, points in zip((1, 13, 25, 37), groups):
        h.run('front', 'rj45', 'eth', start, points, [f'eth{i}' for i in range(start, start + 12)], 'rj45')
    h.run('front', 'sfp28', 'sfp28', 49, sfp28, [f'sfp28-{i}' for i in range(1, 5)], 'sfp')
    h.port('front', 'rj45', 'eth', 53, *mgmt, 'mgmt', 'rj45', role='mgmt', combo_sfp=combo_sfp)
    return _hooked(sku | {
        'screws': False, 'rear_frus': {'psu': [81.0, 162.0]}, 'psu_wh': (68, 34), 'bay_depth': 14,
        'fan_wh': (38, 34), 'fan_r': 14, 'rear_parts': [('fan', x, 0) for x in fans],
        'rear': [('text', 81, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', 162, 19.4, 'PSU 2', 1.5, 'c', 'ink')]
                + [('text', x, 19.4, f'FAN {i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)]}, h)


def ericsson_router_6678():
    # 1RU, 443 x 510 x 44 mm. 30 x QSFP28 (2 x 15), 4 x QSFP56-DD, 2 x OOB MGMT, console, USB-C, 1PPS+ToD. Rear: 1+1 PSU bays and 4+1 fan modules.
    extras = [('rj45', 178, 8.2, 'MGMT 1', 15.7), ('rj45', 178, -8.2, 'MGMT 2', -15.0),
              ('rj45n', 195, 8.2, 'CONSOLE', 15.7), ('rj45n', 195, -8.2, '1PPS/ToD', -15.0),
              ('usbc', 212, 8.2, 'USB-C', 15.7), ('led-green', 209, -8.2, 'PWR', -13.6),
              ('led-off', 217, -8.2, 'STA', -13.6)]
    notes = [_divider(-165), _divider(119), _divider(166), ('text', -27, 19.6, 'QSFP28  100G', 1.4, 'c', 'ink_dim'),
             ('text', 142.5, 19.6, 'QSFP56-DD  400G', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (-216, 9.5, 5.4), 'title': (-216, -3.5, 3.4, 'l'), 'line': (-216, -8.5, -170)}
    fans = [-190 + 42 * i for i in range(5)]
    return _rack('ericsson-6678', 'ericsson', 443, 44, 510, 'Router 6678', [
        ('qsfp', _grid(30, -160, pitch=19.0), 1), ('qsfpdd', _grid(4, 132, pitch=21.0), ['D1', 'D2', 'D3', 'D4'])],
        brand=brand, extras=extras, notes=notes) | {
        'screws': False, 'rear_frus': {'psu': [85, 165]}, 'psu_wh': (68, 34), 'bay_depth': 14,
        'fan_wh': (38, 34), 'fan_r': 14, 'rear_parts': [('fan', x, 0) for x in fans],
        'rear_anchors': [(f'fan_bay_{i}', x, 0) for i, x in enumerate(fans, 1)],
        'rear': [('text', 85, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', 165, 19.4, 'PSU 2', 1.5, 'c', 'ink')]
                + [('text', x, 19.4, f'FAN {i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)]}


# ---------------------------------------------------------------------------
# IND2 indoor successors (Juniper MX301, MikroTik E50UG, Palo Alto PA-560, FortiGate 900G, HPE DL380 Gen12 8SFF).
# Envelopes and inventories are pack-verified (V); panel offsets and the order inside a port group are authored (UNVERIFIED).
# ---------------------------------------------------------------------------
def juniper_mx301():
    # 1RU, 440 x 450 x 44.5 mm. 4 x QSFP56-DD, 6 x QSFP28, 16 x SFP (2 x 8); console / mgmt / USB. Rear: 2 PSU bays, 6 fan bays.
    # Management/console/USB are drawn; the ToD and timing I/O connectors are inventory-only (type and position UNVERIFIED).
    extras = [('console', -207, 8.2, 'CON', 15.7), ('rj45', -191, 8.2, 'MGMT', 15.7), ('usb', -174, 8.2, 'USB', 15.7),
              ('led-off', -207, -8.2, 'ALM', -13.6), ('led-green', -199, -8.2, 'SYS', -13.6),
              ('led-green', -191, -8.2, 'PWR', -13.6)]
    notes = [_divider(-158), _divider(-100), _divider(-27),
             ('text', -128.5, 19.4, 'QSFP56-DD', 1.4, 'c', 'ink_dim'), ('text', -65, 19.4, 'QSFP28', 1.4, 'c', 'ink_dim'),
             ('text', 43.2, 19.4, 'SFP', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (130, 9.5, 5.6), 'title': (130, -3.5, 3.4, 'l'), 'line': (130, -8.5, 205)}
    fans = [-190 + 38.5 * i for i in range(6)]
    psus = [105, 180]
    return _rack('juniper-mx301', 'juniper', 440, 44.5, 450, 'MX301', [
        ('qsfpdd', _grid(4, -140, pitch=23), 0), ('qsfp', _grid(6, -86, pitch=21), 0),
        ('sfp', _grid(16, -10, pitch=15.2), 0)], brand=brand, extras=extras, notes=notes) | {
        'screws': False, 'rear_frus': {'psu': psus, 'fan': fans}, 'psu_wh': (70, 34), 'fan_wh': (35, 34), 'bay_depth': 14,
        'rear': [('text', x, 19.4, f'PSU {i + 1}', 1.5, 'c', 'ink') for i, x in enumerate(psus)]
                + [('text', x, 19.4, f'FAN {i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)]}


def mikrotik_e50ug():
    # Desktop / wall, 113 x 89 x 28 mm. Official datasheet front photo:
    # scale_factor=0.06377 mm/px (113 mm / 1772 px). Five GbE RJ45 centres are
    # x=-13.3, 0.7, 14.9, 29.0, 43.0 mm; the row sits 1.3 mm below centre.
    # Power, reset, PWR LED and USB-A sit left of the port row on the same face.
    brand = {'logo': (-52, 10.2, 4.4), 'title': (52, 10.2, 3.0, 'r'), 'line': None}
    eth = [(-13.3, -1.3), (0.7, -1.3), (14.9, -1.3), (29.0, -1.3), (43.0, -1.3)]
    sku = _rack('mikrotik-e50ug', 'mikrotik', 113, 28, 89, 'E50UG', [
        ('rj45', eth, 1)], brand=brand,
        extras=[('dc', -46.9, -1.0, '', 0), ('reset', -37.4, -3.8, '', 0),
                ('led-green', -32.3, -4.6, 'PWR', -9.2), ('usb', -24.6, -4.2, 'USB', -9.2)])
    sku['front'] += [('text', -46.9, 8.0, 'POWER', 2.1, 'c', 'ink'),
                     ('text', -31.2, -9.8, 'PWR', 1.2, 'c', 'ink_dim'),
                     ('text', -19.2, -9.8, 'PoE IN', 1.0, 'c', 'ink_dim')]
    h = Hooks().run('front', 'rj45', 'eth', 1, eth, [f'ether{i}' for i in range(1, 6)], 'rj45')
    return _hooked(sku | {'ears': False, 'screws': False,
                          'rear': [('text', 30, 6.5, 'MODE', 1.2, 'c', 'ink')],
                          'rear_parts': [('button', 30, -1)]}, h)


def paloalto_pa560():
    # 1RU tray-mounted, 330.2 x 307.3 x 44.2 mm (no rack ears). Flat vendor front-view PNG:
    # scale_factor=0.1817 mm/px (330.2 mm / 1817 px). Pack ports are 16 RJ45, 4 SFP and
    # 4 SFP+; the rear has two fans and a pair of 12 V DC inputs.
    rj = _two_row((-124.8, -110.5, -89.6, -75.4, -54.2, -40.0, -19.1, -4.8), 5.6)
    sfp = _two_row((16.4, 31.1), 7.6)
    sfpp = _two_row((49.0, 63.6), 7.6)
    extras = [('usbc', -48.2, 7.6, 'USB-C', 15.7), ('rj45n', -47.3, 0.4, 'CON', -7.8),
              ('rj45', 99.2, 1.0, 'MGT', 10.0), ('usb', 92.5, -7.6, 'USB', -15.0),
              ('led-green', 113, 7.6, 'PWR', 15.7), ('led-off', 121, -7.6, 'ALM', -15.0)]
    notes = [_divider(-82), _divider(-45), ('text', -95, 15.5, 'RJ-45', 1.4, 'c', 'ink_dim'),
             ('text', 24, 18.3, 'SFP', 1.4, 'c', 'ink_dim'), ('text', 56, 18.3, 'SFP+', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (-161, 13.5, 5.0), 'title': (-161, 4.0, 3.4, 'l'), 'line': None}  # clear of port 1
    sku = _rack('paloalto-pa560', 'paloalto', 330.2, 44.2, 307.3, 'PA-560', [
        ('rj45', rj, 1), ('sfp', sfp, 17), ('sfp', sfpp, 21)],
        brand=brand, extras=extras, notes=notes)
    h = Hooks().run('front', 'rj45', 'eth', 1, rj, [f'ethernet1/{i}' for i in range(1, 17)], 'rj45')
    h.run('front', 'sfp', 'sfp', 17, sfp, [f'ethernet1/sfp{i}' for i in range(1, 5)], 'sfp')
    h.run('front', 'sfp', 'sfp+', 21, sfpp, [f'ethernet1/sfpplus{i}' for i in range(1, 5)], 'sfp', cage='sfp+')
    return _hooked(sku | {
        'ears': False, 'screws': False,
        'rear': [('text', 98, 17.6, 'DC IN 1', 1.4, 'c', 'ink'), ('text', 111, 17.6, 'DC IN 2', 1.4, 'c', 'ink')],
        'rear_parts': [('dc', 98.2, 0), ('dc', 111.0, 0), ('fan', -20.8, 0), ('fan', 34.3, 0)],
        'fan_wh': (38, 38), 'fan_r': 17}, h)


def fortinet_fg900g():
    # 1RU, 432 x 380 x 44.45 mm. Front and rear are the vendor datasheet diagram:
    # scale_factor=0.3630 mm/px (432 mm / 1190 px); row centres are +/-7.3 mm.
    rj1 = _two_row((-115.5, -100.2, -84.9, -69.6), 7.3)
    rj2 = _two_row((-49.7, -34.5, -18.9, -3.5), 7.3)
    sfp = _two_row((33.4, 48.0, 62.8, 77.4), 7.3)
    sfpp = _two_row((100.2, 114.8), 7.3)
    sfp28 = _two_row((131.0, 146.1), 7.3)
    ha = (-135.2, 7.3)
    mgmt = (-135.2, -7.3)
    # HA/MGMT jacks were hooked but never drawn: the plate stayed closed over hooks 33/34
    extras = [('rj45', *ha, 'HA', 15.7), ('rj45', *mgmt, 'MGMT', -15.7),
              ('rj45n', -157.8, 7.3, 'CONSOLE', 15.7), ('usb', -181.1, 7.3, 'USB', 15.7),
              ('usb', -172.7, 7.3, 'USB', 15.7), ('led-green', -197, -7.3, 'STATUS', -13.6),
              ('led-off', -188, -7.3, 'ALARM', -13.6), ('led-off', -179, -7.3, 'HA', -13.6),
              ('led-green', -170, -7.3, 'POWER', -13.6)]
    notes = [_divider(-130), _divider(-58), _divider(26), _divider(88),
             ('text', -93, 19.6, 'GE', 1.4, 'c', 'ink_dim'), ('text', 16, 19.6, 'SFP', 1.4, 'c', 'ink_dim'),
             ('text', 81, 19.6, 'SFP+', 1.4, 'c', 'ink_dim'), ('text', 138, 19.6, 'SFP28', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (176, 9.5, 5.6), 'title': (176, -3.5, 2.6, 'l'), 'line': (176, -8.5, 208)}
    fans, psus = [-190 + 46 * i for i in range(5)], [176, 111]
    sku = _rack('fortinet-fg900g', 'fortinet', 432, 44.45, 380, 'FortiGate 900G', [
        ('rj45', rj1, 1), ('rj45', rj2, 9), ('sfp', sfp, 'S'),
        ('sfp', sfpp, ['X1', 'X2', 'X3', 'X4']),
        ('sfp28', sfp28, ['X5', 'X6', 'X7', 'X8'])], brand=brand, extras=extras, notes=notes)
    h = Hooks()
    h.run('front', 'rj45', 'eth', 1, rj1, [f'port{i}' for i in range(1, 9)], 'rj45')
    h.run('front', 'rj45', 'eth', 9, rj2, [f'port{i}' for i in range(9, 17)], 'rj45')
    h.run('front', 'sfp', 'sfp', 17, sfp, [f'port-sfp{i}' for i in range(1, 9)], 'sfp')
    h.run('front', 'sfp', 'sfp', 25, sfpp, [f'x-sfpplus-{i}' for i in range(1, 5)], 'sfp', cage='sfp+')
    h.run('front', 'sfp28', 'sfp28', 29, sfp28, [f'x-sfp28-{i}' for i in range(1, 5)], 'sfp')
    h.port('front', 'rj45', 'eth', 33, *ha, 'ha', 'rj45', role='ha')
    h.port('front', 'rj45', 'eth', 34, *mgmt, 'mgmt', 'rj45', role='mgmt')
    return _hooked(sku | {
        'screws': False, 'rear_frus': {'psu': psus}, 'psu_wh': (68, 34), 'bay_depth': 14, 'fan_wh': (38, 34), 'fan_r': 14,
        'rear_parts': [('fan', x, 0) for x in fans],
        'rear': [('text', 111, 19.4, 'PWR2', 1.5, 'c', 'ink'), ('text', 176, 19.4, 'PWR1', 1.5, 'c', 'ink')]
                + [('text', x, 19.4, f'FAN{i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)]}, h)


def hpe_dl380_gen12():
    # 2U, 448 x 727 x 87.5 mm. 8 SFF bays (2 x 4; layout order UNVERIFIED), front USB; rear iLO RJ45, 2 x USB, VGA, two OCP 3.0 slots.
    # PSU bay count is UNVERIFIED so none is drawn; PCIe risers and fans are internal/option dependent and not modelled.
    sku = _server('hpe-dl380-gen12', 'hpe', 448, 87.5, 727, 'ProLiant DL380 Gen12', 8, 4, psus=0, bay_wh=(68, 36))
    ocp = (('ocp1', -150, -22, 76, 18), ('ocp2', -62, -22, 76, 18))
    rear = [('text', x, z - 13, f'OCP {i}', 1.3, 'c', 'ink') for i, (_, x, z, _, _) in enumerate(ocp, 1)]
    rear += [('text', 196, 4, 'iLO', 1.3, 'c', 'ink'), ('text', 151, 4, 'USB', 1.3, 'c', 'ink'),
             ('text', 125, 4, 'VGA', 1.3, 'c', 'ink'), ('vents', -40, -34, 100, 20, 6, 3.0, 'slot')]
    # Pack interface 1 = ilo = the dedicated iLO RJ45; position authored by eye (no official rear image reached, preview).
    h = Hooks().port('rear', 'rj45', 'eth', 1, 196, 14, 'ilo', 'rj45', role='mgmt')
    return _hooked(sku | {'rear': rear, 'rear_slots': ocp, 'slot_depth': 10, 'rear_frus': {},
                          'rear_parts': [('rj45', 196, 14), ('usb', 160, 14), ('usb', 142, 14), ('vga', 125, 14)]}, h)


# ---------------------------------------------------------------------------
# Models moved from build_assets.py: envelope, inventory and zone order from the pack (V), pitch and small offsets proportional.
# ---------------------------------------------------------------------------
for _name, _face, _accent, _light in (('draytek', (30, 31, 34), (220, 60, 40), False), ('sangfor', (32, 33, 36), (0, 128, 214), False),
                                      ('ruijie', (44, 46, 50), (230, 40, 40), False), ('forcepoint', (32, 33, 36), (0, 160, 140), False),
                                      ('baicells', (214, 216, 214), (0, 110, 200), True), ('ericsson-grey', (92, 95, 99), (190, 196, 200), False)):
    SKINS[_name] = {'shell': tuple(max(18, c - 10) for c in _face), 'face': _face, 'rear': tuple(c + 14 if not _light else c - 20 for c in _face),
                    'top': _face, 'brushed': .010, 'ink': (42, 46, 50) if _light else (240, 242, 244), 'ink_dim': (104, 110, 116) if _light else (160, 166, 172),
                    'accent': _accent, 'ear': 'ear-white' if _light else 'ear-black', 'font': 'arialbd', 'logo': None, 'logo_aspect': 4.0}


def draytek_vigor3912():
    extras = [('usb', -204, 0, 'USB', -7), ('usb', -188, 0, '', 0), ('reset', -178, 0, 'RST', -7), ('console', -167, 0, 'CONSOLE', -8)]
    extras += _led_row(115, -10, ('ACT', 'USB', 'DMZ'), -15, pitch=10, lit=2)
    sku = _rack('draytek-vigor3912', 'draytek', 443, 45, 285, 'Vigor3912', [
        ('sfp', [(-142, 0), (-123, 0)], ('P1', 'P2')), ('rj45', [(-94, 0), (-77, 0)], ('P3', 'P4')),
        ('rj45', [(-45 + 17 * i, 0) for i in range(8)], [f'P{i}' for i in range(5, 13)])],
        extras=extras, brand={'logo': (-205, 14, 5), 'title': (115, 12, 3.4, 'l'), 'line': None},
        notes=[('text', -132, 12, '10G SFP+', 1.4, 'c', 'ink_dim'), ('text', -85, 12, '2.5G', 1.4, 'c', 'ink_dim')])
    return sku | {'vent_geo': [('slot', 175, -8, 60, 18, 5)], 'rear_parts': [('iec', 165, 0)],
                  'rear': [('text', 165, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('vents', -140, -14, 60, 14, 6, 3.0, 'slot')]}


def draytek_q2200x():
    sku = _rack('draytek-q2200x', 'draytek', 440, 44, 205, 'VigorSwitch Q2200x', [
        ('rj45', _grid(16, -165, pitch=15.0), 1), ('sfp', _grid(4, -20, pitch=17.0), 17)],
        extras=[('console', 155, 0, 'CONSOLE', -8), ('reset', 172, 0, 'RST', -7), ('led-green', 190, 8, 'PWR', 3.4), ('led-green', 190, -8, 'SYS', -13)],
        brand={'logo': (30, 9, 5), 'title': (30, 0, 3.4, 'l'), 'line': None})
    return sku | {'screws': False, 'rear_parts': [('iec', 170, 0)],
                  'rear': [('text', 170, 12.4, 'AC IN', 1.5, 'c', 'ink'), ('vents', -135, -13, 15, 13, 6, 3.0, 'slot')]}


def sangfor_nsf7500():
    xs = [-165 + 21 * i for i in range(8)]
    extras = [('rj45', -198, 18, 'MGMT', 26), ('console', -198, -18, 'CONSOLE', -26)] + [
        (kind, 205, z, name, z - 4.6) for z, kind, name in ((34, 'led-green', 'PWR'), (22, 'led-green', 'RUN'), (10, 'led-off', 'ALM'))]
    sku = _rack('sangfor-nsf7500', 'sangfor', 440, 89, 600, 'Athena NSF-7500A-I', [
        ('rj45', [(x, 18) for x in xs], 1), ('sfp', [(x, -18) for x in xs], 1), ('sfp', [(25 + 21 * i, 0) for i in range(8)], 1)],
        extras=extras, brand={'logo': (25, 32, 6), 'title': (25, 32, 3.6, 'l'), 'line': None},
        notes=[('text', x, z, label, 1.6, 'c', 'ink_dim') for x, z, label in ((-91, 32, 'GE'), (-91, -32, 'SFP'), (98, 12, 'SFP+ 10G'))])
    # two AC supplies (V, brochure); inlets and exhaust drawn as cues, hot-swap is not published
    return sku | {'vent_geo': [('slot', 200, -22, 24, 34, 8)], 'rear_parts': [('iec', x, -24) for x in (190, 150)],
                  'rear': [('text', x, -12, f'AC {i}', 1.6, 'c', 'ink') for i, x in enumerate((190, 150), 1)] + [('vents', -205, -38, 125, 38, 7, 3.4, 'hex')]}


def ericsson_6671():
    extras = [(kind, x, 0, name, -5) for x, kind, name in ((110, 'led-green', 'PWR'), (122, 'led-green', 'STAT'), (134, 'led-off', 'FLT'))]
    sku = _rack('ericsson-6671', 'ericsson-grey', 444, 44, 250, 'Router 6671', [
        ('sfp28', _grid(12, -195, pitch=15.6), 1), ('sfp', _grid(4, -85, pitch=15.6), 13), ('sfp', _grid(4, -5, pitch=15.6), 17)],
        extras=extras, brand={'logo': (60, 14, 5), 'title': (60, 12, 3.2, 'l'), 'line': None},
        notes=[('text', x, 19.8, label, 1.4, 'c', 'ink_dim') for x, label in ((-156, '25GE'), (-77, '10GE'), (3, '1GE COMBO'))])
    # fans are stated without number or place, the feeds not at all: exhaust fields only
    return sku | {'screws': False, 'vent_geo': [('slot', 185, 0, 50, 30, 7)],
                  'rear': [('vents', x - 18, -17, x + 18, 17, 6, 3.4, 'hex') for x in (-100, -50, 0)]}


def ruijie_nbr6215():
    xs = [-115 + 29 * i for i in range(8)]
    names = ('WAN0', 'LAN0', *(f'GE{i}' for i in range(1, 7)))  # which socket has which name is UNVERIFIED
    extras = [('led-green', -204, z, name, z - 4.4) for z, name in ((14, 'PWR'), (3, 'SYS'), (-8, 'SATA'))]
    extras += [('reset', -188, 0, 'RST', -6), ('console', -170, 0, 'CONSOLE', -8), ('usb', -150, 7.4, 'USB', 14), ('usb', -150, -7.4, '', 0)]
    sku = _rack('ruijie-nbr6215', 'ruijie', 440, 43.6, 200, 'RG-NBR6215-E', [
        ('rj45', [(x, -3) for x in xs], names), ('sfp', [(149, -3), (130, -3)], ('SFP', 'SFP+'))],
        extras=extras, brand={'logo': (165, 12, 5), 'title': (214, 15, 2.4, 'r'), 'line': None})
    # rear order AC, switch, SATA bay, two blanks, ground: hardware guide figure 1-6 (V)
    return sku | {'screws': False, 'rear_parts': [('iec', -195, 0), ('switch', -168, 0), ('blank', -98, 0, 96, 32), ('blank', 8, 0, 74, 32), ('blank', 92, 0, 74, 32), ('ground', 207, 0)],
                  'rear': [('text', -98, 18.8, 'SATA', 1.3, 'c', 'ink_dim'), ('vents', 134, -16, 196, 16, 6, 3.0, 'slot')]}


def forcepoint_n60l():
    extras = [('sim', -92, 0, 'SIM', -6), ('usb', -66, 0, 'USB', -8)]
    extras += [('led-green' if i < 2 else 'led-off', -30 + 16 * (i % 4), 6 - 12 * (i // 4), f'{i % 4 + 1} {"LINK" if i < 4 else "ACT"}', 1.4 - 12 * (i // 4)) for i in range(8)]
    extras += [('led-green', 48, z, name, z - 3.8) for z, name in ((12, 'STATUS'), (1, 'MGMT'), (-10, 'HA'))]
    extras += [(kind, 78, z, name, z - 3.8) for z, kind, name in ((12, 'led-off', 'LTE'), (1, 'led-green', 'PWR'), (-10, 'led-green', 'SSD'))]
    sku = _r5b_desktop('forcepoint-n60l', 'forcepoint', 225, 44, 150, 'N60L', [], extras, chamfer=3)
    return sku | {'button_action': 'power', 'rear_ports': {'rj45': [(x, z) for x in (-47, -31) for z in (7.4, -7.4)]},
                  'rear_parts': [('ground', -98, -10), ('dc', -78, -6), ('console', 6, 7.4), ('usb', 6, -8), ('button', 83, -6, 'power'), ('coax', -98, 12), ('coax', 98, 12)],
                  'rear': [('text', x, z, label, 1.3, 'c', 'ink') for x, z, label in ((-78, 3, '12V DC'), (-39, 16, 'ETH 1-4'), (6, 16, 'CONSOLE'), (83, 1, 'POWER'))]}


def baicells_neutrino430():
    # 220 x 220 x 48 mm; the strip holds 12 V DC, GPS, WAN/PoE+ and OPT in this order (V), on which edge is UNVERIFIED; so are the lights' offsets
    sku = _r5b_desktop('baicells-neutrino430', 'baicells', 220, 48, 220, 'Neutrino430', [('rj45', [(18, 0)], ('WAN/PoE+',)), ('sfp', [(50, 0)], ('OPT',))],
                       [('dc', -46, 0, '12V DC', -8), ('sma', -14, 0, 'GPS', -13)], chamfer=5)
    return sku | {'top': [('ring', 0, 10, 82, .6, 'ink_dim'), ('vents', -52, -42, 52, 62, 7, 3.0, 'hex')],
                  'top_lamps': [(name, x, -92, palette) for name, x, palette in (('power', -18, 'led-green'), ('cell2', -6, 'led-green'), ('cell1', 6, 'led-green'), ('alm', 18, 'led-red'))]}


def _auto_silk(fn):
    """Every device with front port rows gets silkscreen brackets derived from its anchors (existing `silk` is kept). A row group is
    emitted only when its bbox encloses exactly its own ports; its label is skipped when printed text already sits at that spot."""
    def build():
        sku = fn()
        if sku.get('silk') or not sku.get('ports'):
            return sku
        front, silk = list(sku['front']), []
        allp = [p for v in sku['ports'].values() for p in v] + list(sku.get('eth', [])) + list(sku.get('sfp', []))
        allp += [(b[1], b[2]) for b in sku.get('bays', [])] + [(e[1], e[2]) for e in sku.get('extras', [])]
        allp += [(h['x'], h['z']) for h in sku.get('hooks', []) if h['t'] == 'port' and h['plane'] == 'front']
        for kind, pts in sku['ports'].items():
            rows = {}
            for pt in pts:
                rows.setdefault(round(pt[1], 1), []).append(pt)
            for row in rows.values():
                if len(row) < 3:
                    continue
                x0, x1 = min(x for x, _ in row) - 7.4, max(x for x, _ in row) + 7.4
                z0, z1 = min(z for _, z in row) - 5.9, max(z for _, z in row) + 5.9
                if {p for p in allp if x0 < p[0] < x1 and z0 < p[1] < z1} != set(row):
                    continue
                if any(it[0] in ('text', 'line') and x0 - 2 < it[1] < x1 + 2 and z1 - 1.5 < it[2] < z1 + 3.5 for it in sku['front']):
                    continue  # printed art already sits at the bracket line; do not overprint
                _group(front, silk, f'{kind}-{len(silk) + 1}', row, '', side=1, pad=1.4)
        return sku | {'front': front, 'silk': silk} if silk else sku
    return build


SKUS = {
    'c9300': c9300, 'c8235': c8235, 'c9500': c9500, 'asr9006': asr9006, 'c9166': c9166,
    'mx204': mx204, 'qfx5120': qfx5120,
    'ccr2004': ccr2004, 'ccr2116': ccr2116, 'crs326': crs326, 'rb5009': rb5009,
    'hex': hex_rb750, 'cap-ax': cap_ax, 'ltap': ltap,
    'icx7850': icx7850,
    'huawei-bbu5900': huawei_bbu5900, 'huawei-ma5800-x7': huawei_ma5800_x7,
    'huawei-ma5800-x2': huawei_ma5800_x2, 'huawei-ne40e': huawei_ne40e,
    'huawei-s5735': huawei_s5735, 'huawei-eg8145': huawei_eg8145,
    'nokia-lightspan-fx16': nokia_lightspan_fx16, 'nokia-1830-pss32': nokia_1830_pss32,
    'dzs-velocity-v14': dzs_velocity_v14, 'iskratel-lumia-t14': iskratel_lumia_t14,
    'raisecom-iscom6860': raisecom_iscom6860, 'raisecom-iscom6800e-7': raisecom_iscom6800e7,
    'zte-c620': zte_c620, 'zte-f6600p': zte_f6600p,
    'arista-7050sx3': arista_7050sx3, 'arista-7050cx3': arista_7050cx3,
    'fortinet-fg120g': fortinet_fg120g,
    'paloalto-pa3410': paloalto_pa3410, 'paloalto-pa5550': paloalto_pa5550,
    'ubiquiti-udm-pro': ubiquiti_udm_pro, 'ubiquiti-usw-pro-48': ubiquiti_usw_pro_48,
    'ubiquiti-u6-pro': ubiquiti_u6_pro, 'ubiquiti-u7-pro': ubiquiti_u7_pro,
    'aruba-2930f': aruba_2930f,
    'dell-r760': dell_r760, 'lenovo-sr650-v4': lenovo_sr650_v4,
    'supermicro-sys112': supermicro_sys112, 'gigabyte-r264': gigabyte_r264,
    'inspur-nf5280g7': inspur_nf5280, 'qct-d55q-2u': qct_d55q, 'wiwynn-sv328r': wiwynn_sv328r,
    'netapp-aff-a90': netapp_aff_a90, 'ibm-fs5600': ibm_fs5600,
    'pure-x70-r5': pure_x70_r5, 'hitachi-vsp-one': hitachi_vsp_one,
    'tplink-er8411': tplink_er8411, 'tplink-sg3428x': tplink_sg3428x,
    'netgear-m4300': netgear_m4300, 'dlink-dgs3630': dlink_dgs3630, 'zyxel-xgs4600': zyxel_xgs4600,
    'ruckus-icx8200': ruckus_icx8200, 'ruckus-r770': ruckus_r770,
    'h3c-s6530x': h3c_s6530x, 'allied-x230': allied_x230, 'fs-s5860': fs_s5860,
    'moxa-mds-g4028': moxa_mds_g4028, 'moxa-edr-g9010': moxa_edr_g9010,
    'checkpoint-1800': checkpoint_1800, 'sophos-xgs3300': sophos_xgs3300,
    'sonicwall-nsa2800': sonicwall_nsa2800, 'watchguard-m395': watchguard_m395,
    'watchguard-m695': watchguard_m695, 'barracuda-f400c': barracuda_f400c,
    'hillstone-a2600': hillstone_a2600, 'stormshield-sn2200': stormshield_sn2200,
    'netgate-8200': netgate_8200,
    'edgecore-as7726': edgecore_as7726, 'netberg-aurora615': netberg_aurora615,
    'netberg-aurora830': netberg_aurora830, 'ufispace-s9600': ufispace_s9600,
    'nvidia-sn5600': nvidia_sn5600, 'ciena-6500': ciena_6500,
    'smartoptics-dcpm': smartoptics_dcpm, 'padtec-combiner': padtec_combiner,
    'ekinops-c200hc': ekinops_c200hc, 'fujitsu-t310': fujitsu_t310,
    'adtran-fsp3000': adtran_fsp3000, 'adtran-sdx6320': adtran_sdx6320,
    'ceragon-ip50gp': ceragon_ip50gp, 'radwin-jet-duo': radwin_jet_duo,
    'tarana-g2': tarana_g2, 'mimosa-b6x': mimosa_b6x, 'cambium-xv3': cambium_xv3,
    'fiberhome-an5506': fiberhome_an5506, 'skyworth-gn630v': skyworth_gn630v,
    'glcom-x822u': glcom_x822u, 'comtrend-grg4361': comtrend_grg4361,
    'hitron-nova2208': hitron_nova2208, 'actiontec-xg99m': actiontec_xg99m,
    'vantiva-fxa530z': vantiva_fxa530z, 'humax-bgw320': humax_bgw320,
    'ericsson-baseband-6648': ericsson_baseband_6648,
    'cisco-n93180yc-fx3': cisco_n93180yc_fx3, 'cisco-n9364d-gx2a': cisco_n9364d_gx2a, 'nvidia-dgx-h100': nvidia_dgx_h100, 'nokia-ixr-d3l': nokia_ixr_d3l, 'nokia-sr1se': nokia_sr1se,
    'solid-nbiu': solid_nbiu, 'benetel-ran650': benetel_ran650,
    'airspan-airstrand2200': airspan_airstrand2200, 'samsung-mt6402': samsung_mt6402,
    'mavenir-mr44ea': mavenir_mr44ea, 'comba-cws4240': comba_cws4240,
    'grandstream-gwn7660': grandstream_gwn7660, 'engenius-ecw230': engenius_ecw230,
    'araknis-an520': araknis_an520, 'hikvision-3wap622': hikvision_3wap622,
    'peplink-ap-one-ax': peplink_ap_one_ax, 'tenda-i27': tenda_i27,
    'fortinet-fg700g': fortinet_fg700g, 'fortinet-fg200g': fortinet_fg200g,
    'sonicwall-nssp15700': sonicwall_nssp15700, 'celestica-ds5000': celestica_ds5000,
    'celestica-es1500': celestica_es1500, 'ericsson-6678': ericsson_router_6678,
    'draytek-vigor3912': draytek_vigor3912, 'draytek-q2200x': draytek_q2200x, 'sangfor-nsf7500': sangfor_nsf7500, 'ericsson-6671': ericsson_6671,
    'ruijie-nbr6215': ruijie_nbr6215, 'forcepoint-n60l': forcepoint_n60l, 'baicells-neutrino430': baicells_neutrino430,
    'juniper-mx301': juniper_mx301, 'mikrotik-e50ug': mikrotik_e50ug, 'paloalto-pa560': paloalto_pa560, 'fortinet-fg900g': fortinet_fg900g, 'hpe-dl380-gen12': hpe_dl380_gen12,
}


# ---------------------------------------------------------------------------
# PWR-1 power equipment (UPS, EBM-ready UPS, PDU, ATS PDU, -48 V shelves, floor cabinets).
# Envelopes, connector types/counts, slots and the data-sheet features come from the pack records (research
# power-source-p1); every position, colour and decorative offset below is an authored cue and the layout
# order is UNVERIFIED. Face atlases carry only generated labels and vent patterns; logos are re-drawings.
# ---------------------------------------------------------------------------
for _name, _face, _accent, _aspect, _light in (
    ('apc', (31, 33, 36), (74, 168, 66), 3.0, False),
    ('vertiv', (28, 29, 31), (250, 200, 12), 4.2, False),
    ('cyberpower', (32, 33, 36), (214, 38, 44), 5.2, False),
    ('raritan', (36, 37, 40), (234, 98, 30), 3.6, False),
    ('delta', (212, 216, 220), (0, 96, 170), 3.6, True),
):
    SKINS[_name] = {
        'shell': tuple(max(16, c - 10) for c in _face), 'shell_rough': .56, 'shell_metal': .18 if _light else .34,
        'face': _face, 'face_rough': .46, 'face_metal': .12 if _light else .30,
        'rear': tuple(max(20, c - 24) if _light else c + 40 for c in _face),
        'top': tuple(max(20, c - 5) if _light else c + 8 for c in _face), 'brushed': .010,
        'ink': (42, 46, 50) if _light else (240, 242, 244),
        'ink_dim': (104, 110, 116) if _light else (156, 162, 168),
        'accent': _accent, 'ear': 'ear-white' if _light else 'ear-black',
        'font': 'arialbd', 'logo': _name, 'logo_aspect': _aspect,
    }


SKINS['cisco-ap'] = SKINS['engenius'] | {'accent': SKINS['cisco']['accent'], 'logo': 'cisco', 'logo_aspect': SKINS['cisco']['logo_aspect']}


def _pwr(prefix, skin, W, H, L, model, sub, logo, front=(), rear=(), fparts=(), rparts=(), **kw):
    """Data-driven power device. fparts / rparts: (kind, x, z, ...) parts the builder turns into geometry."""
    lx, lz, lh = logo
    items = [('logo', skin, lx, lz, lh)]
    if model:
        items.append(('text', lx, lz - lh / 2 - 5.2, model, 2.4, 'l', 'ink'))
    if sub:
        items.append(('text', lx, lz - lh / 2 - 9.8, sub, 1.4, 'l', 'ink_dim'))
    wide = W > 150 and L > 120
    top = [('vents', -W / 2 + 25, -L / 2 + 30, W / 2 - 25, L / 2 - 30, 8, 3.4, 'slot')] if wide else []
    return {'prefix': prefix, 'skin': skin, 'W': W, 'H': H, 'L': L, 'front': items + list(front), 'rear': list(rear),
            'top': top, 'fparts': list(fparts), 'rparts': list(rparts), 'ears': 150 < W < 470, 'screws': False, **kw}


def vertiv_gxt5():
    c13 = [(x, z) for z in (21, -21) for x in (-175, -148, -121)]
    return _pwr('vertiv-gxt5', 'vertiv', 430, 85, 540, 'Liebert GXT5', 'GXT5-3000IRT2UXL  3000 VA online UPS', (-203, 26, 6),
                front=[('frame', -207, -38.5, 207, 38.5, .45, 'ink_dim')],
                rear=[('text', -148, 34, 'OUTPUT', 1.5, 'c', 'ink'), ('text', 172, 34, 'INPUT', 1.5, 'c', 'ink'),
                      ('text', 95, 33.5, 'DRY CONTACTS', 1.3, 'c', 'ink'), ('text', 60, -36, 'INTELLISLOT', 1.4, 'c', 'ink'),
                      ('vents', 112, -38, 205, -6, 6, 3.0, 'slot')],
                fparts=[('lcd', 118, 0, 64, 40, 3), ('btn', 168, 12, 3.0), ('btn', 168, -12, 3.0), ('btn', 184, 12, 3.0),
                        ('btn', 184, -12, 3.0), ('btn', 203, 0, 3.8)],
                rparts=[('c13', x, z) for x, z in c13] + [('c19', -78, 0), ('c20', 172, 22), ('brk', 130, 22, 14, 22),
                                                           ('term', 95, 24, 44, 14, 4), ('bay', 'card1', 60, -16, 75.5, 37, 30),
                                                           ('screw', 192, -20)],
                ebm=(2, 2, 10))


def apc_smt3000():
    # Rear offsets measured on the official orthographic rear photo (download.se.com SPD_CENZ-AW7THD_B_H, 1500x1500 px, scale_factor 0.3000 mm/px = 432 mm / 1440 px);
    # mirrored (seen from behind). Front LCD only from an in-rack render (perspective-free but low contrast, +/-4 mm), so the device stays preview.
    # S4 hooks (preview): outlet_01-08 = C13, outlet_09 = C19 (pack order), inlet_1 = C20, scr_main = front LCD; rear x as drawn. The four front keys have no
    # published function mapping, so no btn_ nodes.
    h = Hooks()
    for i, (x, z) in enumerate([(x, z) for z in (19.7, -15.5) for x in (-176.1, -152.6, -129.2, -105.5)] + [(-55.8, 17.3)]):
        h.items.append({'t': 'empty', 'name': f'outlet_{i + 1:02d}', 'plane': 'rear', 'x': x, 'z': z,
                        'extras': {'type': 'iec-c13' if i < 8 else 'iec-c19', 'ordinal': i + 1}})
    h.items.append({'t': 'empty', 'name': 'inlet_1', 'plane': 'rear', 'x': -53.4, 'z': -19.1, 'extras': {'type': 'iec-c20', 'ordinal': 1}})
    h.items.append({'t': 'empty', 'name': 'scr_main', 'plane': 'front', 'x': 135, 'z': 6, 'extras': {'kind': 'lcm', 'w_mm': 60.0, 'h_mm': 28.0}})
    return _pwr('apc-smt3000', 'apc', 432, 86, 683, 'Smart-UPS', 'SMT3000RMI2UC  3000 VA line-interactive', (-205, 26, 6),
                front=[('frame', -207, -39, 207, 39, .45, 'ink_dim')],
                rear=[('text', -141, 35, 'OUTPUT', 1.5, 'c', 'ink'), ('text', -95, -19, 'INPUT', 1.5, 'c', 'ink'),
                      ('text', 174, -4, 'SMARTSLOT', 1.4, 'c', 'ink'), ('text', 164, -34, 'SMARTCONNECT', 1.2, 'c', 'ink'),
                      ('vents', -2, 0, 66, 36, 6, 3.0, 'slot')],
                fparts=[('lcd', 135, 6, 60, 28, 3)] + [('btn', 105 + 20 * i, -20, 3.0) for i in range(4)] + [('btn', 192, 0, 3.8)],
                rparts=[('c13', x, z) for z in (19.7, -15.5) for x in (-176.1, -152.6, -129.2, -105.5)]
                + [('c19', -55.8, 17.3), ('c20', -53.4, -19.1), ('rj45', 173.9, -22.2), ('rj45', 154.2, -22.2),
                   ('bay', 'card1', 174.2, 19, 63, 36, 30), ('screw', 192, -26)]) | {'hooks': h.items}


def apc_srt5k():
    return _pwr('apc-srt5k', 'apc', 432, 130, 719.4, 'Smart-UPS SRT', 'SRT5KRMXLI  5000 VA online, extended runtime', (-192, 44, 8),
                front=[('frame', -207, -62, 207, 62, .45, 'ink_dim'), ('frame', -200, -52, 100, 52, .4, 'ink_dim')],
                rear=[('text', -165, 61, 'OUTPUT', 1.5, 'c', 'ink'), ('text', -75, 61, 'OUTPUT', 1.5, 'c', 'ink'),
                      ('text', 100, 61, 'HARD-WIRE INPUT', 1.4, 'c', 'ink'), ('text', 172, 61, 'IEC INPUT', 1.4, 'c', 'ink'),
                      ('text', 75, -62, 'NMC / SMARTSLOT', 1.4, 'c', 'ink'), ('text', 178, 2, 'SERIAL  USB  EPO', 1.3, 'c', 'ink'),
                      ('vents', -205, -62, -30, -8, 6, 3.0, 'slot')],
                fparts=[('lcd', 140, 15, 66, 34, 3)] + [('btn', 110 + 20 * i, -22, 3.2) for i in range(4)] + [('btn', 195, 15, 4.0)],
                rparts=[('c13', x, z) for z in (46, 22) for x in (-190, -163, -136)]
                + [('c19', x, z) for z in (44, 18) for x in (-92, -58)]
                + [('term', 100, 40, 70, 34, 3), ('c20', 172, 44), ('bay', 'card1', 75, -1, 121, 38, 30),
                   ('bay', 'card2', 75, -43, 121, 38, 30), ('rj45', 158, -10), ('sock', 178, -10, 12, 9), ('sock', 198, -10, 10, 10)],
                ebm=(3, 3, 10))


def apc_srtl3k():
    return _pwr('apc-srtl3k', 'apc', 432, 43, 560, 'Smart-UPS Ultra', 'SRTL3KRM1UIC  3000 VA Li-ion online', (-192, 8, 5),
                front=[('frame', -200, -17, 80, 17, .4, 'ink_dim')],
                rear=[('text', -165, 17.5, 'OUTPUT', 1.4, 'c', 'ink'), ('text', 185, 14.5, 'INPUT', 1.4, 'c', 'ink')],
                fparts=[('lcd', 125, 0, 70, 30, 3), ('btn', 192, 0, 3.8)],
                rparts=[('c13', x, 0) for x in (-190, -163, -136)] + [('c19', -92, 0), ('c19', -56, 0), ('sock', 110, 0, 12, 9),
                                                                      ('rj45', 128, 0), ('rj45', 146, 0), ('c20', 185, 0)])


def _cyber_ol(prefix, model, outlets):
    return _pwr(prefix, 'cyberpower', 433, 88, 600, model, 'Online UPS 3000 VA / 2700 W', (-206, 28, 6),
                rear=[('text', 42, 34, 'EXPANSION PORT', 1.35, 'c', 'ink'),
                      ('text', -145, 39, 'OUTPUT', 1.35, 'c', 'ink'),
                      ('text', -48, 39, 'INPUT', 1.25, 'c', 'ink'),
                      ('text', 181, 34, 'RELAY / EPO', 1.2, 'c', 'ink')],
                fparts=[('ventslots', -82, 0, 242, 72, 15), ('ventslots', 177, 0, 66, 72, 15),
                        ('lcd', 74, -2, 86, 34, 3),
                        ('led', 45, 22, 'led-green'), ('led', 58, 22, 'led-amber'),
                        ('led', 71, 22, 'led-off'), ('led', 84, 22, 'led-off'),
                        ('btn', 43, -25, 3.0), ('btn', 59, -25, 3.0), ('btn', 75, -25, 3.0),
                        ('btn', 91, -25, 3.0), ('btn', 107, -25, 3.0), ('btn', 191, 22, 3.3)],
                rparts=[('fan', 132, 0, 72, 72, 31, 7),
                        ('sock', 194, 18, 10, 8), ('sock', 194, 0, 10, 15),
                        ('term', 174, -20, 24, 13, 3),
                        ('bay', 'card1', 47, -13, 54, 36.1, 30),
                        ('rj45', 2, 10), ('rj45', 2, -12)] + outlets,
                ebm=(2, 2, 10))


def cyberpower_ol3000e():
    return _cyber_ol('cyberpower-ol3000e', 'OL3000ERTXL2U',
                     [('c13', x, z) for z in (18, -18) for x in (-112, -140, -168, -196)]
                     + [('c19', -51, -22), ('c20', -51, 20),
                        ('redbrk', -84, 20, 12, 16), ('redbrk', -84, -18, 12, 16)])


def cyberpower_ol3000():
    return _cyber_ol('cyberpower-ol3000', 'OL3000RTXL2U',
                     [('n520', x, z) for z in (17, -18) for x in (-101, -132, -163)]
                     + [('l530', -196, 0), ('boot', -55, -19, 8.5),
                        ('redbrk', -55, 19, 12, 16), ('brk', -102, 37, 12, 14),
                        ('brk', -143, 37, 12, 14)])


def raritan_px4():
    return _pwr('raritan-px4', 'raritan', 56, 1515, 65, None, None, (-26, 690, 7), atlas_w=128, shift_z=12, boot=(10, 8),
                fparts=[('rj45', -5, 740), ('rj45', -5, 724)]
                + [('c13l', -5, 650 - 30 * i) for i in range(12)] + [('cxl', -5, 270 - 36 * i) for i in range(12)]
                + [('led', 19, 650 - 30 * i, 'led-green') for i in range(12)]
                + [('led', 19, 270 - 36 * i, 'led-green') for i in range(12)]
                + [('brk', -5, -520, 14, 22), ('brk', -5, -570, 14, 22)])


def apc_apdu9941():
    return _pwr('apc-apdu9941', 'apc', 55, 1805, 46, None, None, (-25, 868, 7), atlas_w=128, shift_z=12, boot=(10, 8),
                fparts=[('c13', -2, 830 - 28 * i) for i in range(21)] + [('c19', -2, 205 - 45 * i) for i in range(3)]
                + [('brk', -2, -700, 14, 22)])


def cyberpower_pdu44005():
    return _pwr('cyberpower-pdu44005', 'cyberpower', 433, 44, 215, 'PDU44005', None, (-206, 9, 5),
                front=[('frame', 106, -18, 176, 18, .4, 'ink_dim')],
                rear=[('text', -106, 17.5, 'OUTPUT', 1.4, 'c', 'ink'), ('text', 110, 17.5, 'INPUT A', 1.3, 'c', 'ink'),
                      ('text', 160, 17.5, 'INPUT B', 1.3, 'c', 'ink')],
                fparts=[('lcd', 140, 0, 62, 28, 3)] + [('btn', 186 + 14 * c, 8 - 16 * r, 2.5) for c in range(2) for r in range(2)],
                rparts=[('c13', -190 + 24 * i, 0) for i in range(8)] + [('c19', 16, 0), ('c19', 52, 0), ('c20', 110, 0), ('c20', 160, 0)])


def _rect_bays(xs, z, w, h, depth, prefix='rect'):
    return [('bay', f'{prefix}{i + 1}', x, z, w, h, depth) for i, x in enumerate(xs)]


# NetSure 7100 Standard, 5U: breakers of 13 mm on a DIN rail behind the front cover, 29 for loads and 4 for the batteries (mm, x from
# the middle, right to left as Vertiv puts the large ones on the left). frontend/src/lib/three/dcPlant.ts holds the same figures.
NETSURE = {'x0': 208.0, 'pitch': 13.0, 'n': 33, 'top': 74.0, 'mouth': 52.0, 'clamp': 100.0, 'stud': 138.0, 'cover_z': -66.0}


def vertiv_netsure7100():
    """Front as the data sheet's photograph (MKA4L0UKNETS347, 2021) shows it: five rectifiers in one row at the bottom, the NCU above
    them at the left, and one cover over the distribution. What is under the cover: installation manual 10097821-01-UM, fig. 4.3 and 7.2."""
    return _pwr('vertiv-netsure7100', 'vertiv', 442, 221.5, 442, None, None, (-203, 50, 9),
                front=[('text', 160, 62, 'NetSure DC Power', 3.4, 'c', 'ink')],
                fparts=_rect_bays((-176, -88, 0, 88, 176), -88, 86.0, 42.0, 80.0))


def vertiv_pss4850():
    return _pwr('vertiv-pss4850', 'vertiv', 584.2, 133.35, 444.5, None, None, (-290, 0, 5),
                rparts=[('ventslots', 0, 0, 500, 110, 7, 5.0)],  # same authored exhaust area, now real slots (RC4 triage)
                fparts=_rect_bays([-225 + 90 * i for i in range(6)], 0, 85.7, 132.2, 80.0))


def vertiv_inverter():
    return _pwr('vertiv-invcassette', 'vertiv', 482.5, 44.1, 367, None, None, (-239, 0, 3.5),
                front=[('text', 0, 17.5, 'INVERTER MODULES', 1.2, 'c', 'ink_dim')],
                rear=[('text', 150, 15.5, 'DC INPUT', 1.3, 'c', 'ink')],
                fparts=_rect_bays((-150, 0, 150), 0, 140.0, 38.0, 60.0, 'inv'),
                rparts=[('term', 150, 0, 60, 24, 2), ('screw', 205, 0), ('ventslots', -65, 0, 310, 36, 6, 4.0)])  # exhaust: real slots


def _cabinet(prefix, skin, W, H, L, model, logo, lcd=None):
    """Floor UPS cabinet for fidelity_devices.build_cabinet: header (logo, model, optional LCD) above a recessed door
    with louvre bands, plinth and a louvred rear. Door/louvre/plinth sizes and the module anchors are authored cues."""
    lz, lh = logo[1], logo[2]
    header = min(lz - lh / 2, lcd[2] - lcd[4] / 2 if lcd else lz - lh / 2) - 40   # door top sits below logo and LCD
    plinth = 90.0
    door_h = header - (-H / 2 + plinth + 22)
    louvres = [(header - 40 - 110, 220, 14), (-H / 2 + plinth + 60 + 150, 300, 18)]
    if door_h < 900:   # short cabinet: one centred band
        louvres = [(-H / 2 + plinth + 22 + door_h / 2, door_h * .45, 14)]
    pm = [(f'slot_pm{i + 1}', 0, 180 - 88.9 * i) for i in range(4)]  # module bay positions UNVERIFIED
    sku = _pwr(prefix, skin, W, H, L, model, None, logo, atlas_w=256, face_px_mm=1.5)  # a face of 600 x 2000 mm with one model name on it
    return sku | {'cabinet': {'plinth': plinth, 'door_top': header, 'louvres': louvres, 'lcd': lcd,
                              'rear_louvres': [(plinth / 2 + 20, H - plinth - 260, 46)], 'anchors': pm}}


def delta_dph80k():
    return _cabinet('delta-dph80k', 'delta', 600, 1445, 850, 'Modulon DPH-80K', (-270, 640, 40), ('lcd', 0, 540, 240, 150, 3))


def huawei_ups5000():
    return _cabinet('huawei-ups5000e', 'huawei', 600, 2000, 850, 'UPS5000-E-120K-FM', (-270, 900, 44))


SKUS.update({
    'vertiv-gxt5': vertiv_gxt5, 'apc-smt3000': apc_smt3000, 'apc-srt5k': apc_srt5k, 'apc-srtl3k': apc_srtl3k,
    'cyberpower-ol3000e': cyberpower_ol3000e, 'cyberpower-ol3000': cyberpower_ol3000,
    'raritan-px4': raritan_px4, 'apc-apdu9941': apc_apdu9941, 'cyberpower-pdu44005': cyberpower_pdu44005,
    'vertiv-netsure7100': vertiv_netsure7100, 'vertiv-pss4850': vertiv_pss4850, 'vertiv-invcassette': vertiv_inverter,
    'delta-dph80k': delta_dph80k, 'huawei-ups5000e': huawei_ups5000,
})


# ---------------------------------------------------------------------------
# VB-4 batch 1 chassis (ALE OS6560, Juniper EX4400, ZTE ZXR10 5960/9900, BDCOM, C-DATA, VSOL, Extreme SLX 9740,
# CyberPower PDU81105, Delta DPS 2900B, Eaton 5PX/9PX, Vertiv Geist VP8886).
# Envelopes are the pack-verified (V) chassis dimensions; inventories follow the pack records. Every panel offset,
# slot orientation (row or column), colour and decorative part is an authored cue and the layout order is UNVERIFIED.
# ---------------------------------------------------------------------------
for _name, _face, _accent, _light in (
    ('ale', (58, 63, 72), (0, 134, 206), False),
    ('bdcom', (226, 228, 225), (0, 112, 185), True),
    ('cdata', (228, 231, 229), (0, 128, 88), True),
    ('vsol', (222, 225, 224), (206, 52, 38), True),
    ('extreme', (226, 227, 229), (122, 48, 150), True),
    ('eaton', (30, 32, 36), (38, 156, 238), False),
):
    SKINS[_name] = {
        'shell': tuple(max(18, c - 10) for c in _face), 'shell_rough': .56, 'shell_metal': .28 if _light else .36,
        'face': _face, 'face_rough': .46, 'face_metal': .18 if _light else .32,
        'rear': tuple(max(20, c - 24) if _light else c + 40 for c in _face),
        'top': tuple(max(20, c - 5) if _light else c + 8 for c in _face), 'brushed': .012,
        'ink': (42, 46, 50) if _light else (240, 242, 244),
        'ink_dim': (104, 110, 116) if _light else (156, 162, 168),
        'accent': _accent, 'ear': 'ear-white' if _light else 'ear-black',
        'font': 'arialbd', 'logo': _name, 'logo_aspect': 4.0,
    }


def _card_rows(ids, x, z0, pitch, w, h):
    """Horizontal card slots stacked top to bottom: (slot id, x, z, w, h)."""
    return [(slot, x, z0 - pitch * i, w, h) for i, slot in enumerate(ids)]


def ale_os6560():
    # 1RU, 440 x 350 x 44 mm (datasheet matrix). 48 PoE+ RJ45, 2 SFP, 4 SFP+; the hardware guide shows the
    # rear slide-in PSU service face, and the official PSU table publishes its 40 x 73 x 185 mm H x W x L envelope.
    rj, sfp, sfpp = _grid(48, -176, pitch=12.4, gap_every=12, gap=4.0), _grid(2, 128, rows=2, pitch=14.3), _grid(4, 148, pitch=16.0)
    extras = [('console', -207, 8.2, 'CON', 15.7), ('usb', -207, -8.2, 'USB', -15.0),
              ('led-green', -197, -8.2, 'PWR', -13.6), ('led-off', -190, -8.2, 'ALM', -13.6)]
    notes = [_divider(-185), ('text', 156, 19.6, 'SFP / SFP+', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (178, 9.5, 5.4), 'title': (178, -3.5, 2.4, 'l'), 'line': (178, -8.5, 212)}
    sku = _rack('ale-os6560-p48x4', 'ale', 440, 44, 350, 'OS6560-P48X4', [
        ('rj45', rj, 1), ('sfp', sfp, 49), ('sfp', sfpp, 51)], brand=brand, extras=extras, notes=notes) | {
        'screws': False, 'rear_frus': {'psu': [-150, -70]}, 'psu_wh': (73, 40), 'bay_depth': 14,
        'rear': [('text', -150, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', -70, 19.4, 'PSU 2', 1.5, 'c', 'ink'),
                 ('vents', 0, -16, 200, 16, 6, 3.0, 'slot')]}
    return _hook_ports(sku, [('rj45', 48, 'rj45', 'eth', 'eth{n}', 'rj45', {'poe': 'poe+'}), ('sfp', 2, 'sfp', 'sfp', 'sfp{n}', 'sfp', {}), ('sfp', 4, 'sfp', 'sfp', 'sfp+{n}', 'sfp', {'cage': 'sfp+'})])


def juniper_ex4400():
    # 1RU, 441.7 x 399 x 43.7 mm without PSU or fan modules. Juniper hardware guide
    # Figure 25 (front, scale_factor=0.5677 mm/px = 441.7 / 778) and Figure 28 (rear,
    # scale_factor=0.5054 mm/px = 441.7 / 874). RJ45 labels are 0-47, even on the top
    # row and odd on the bottom, per Juniper's interface-naming convention.
    groups = [
        _two_row((-207.2, -193.0, -178.8, -164.6, -151.0, -136.8), 10.4),
        _two_row((-117.5, -103.3, -90.7, -76.5, -62.3, -48.7), 10.4),
        _two_row((-28.0, -14.4, -0.3, 13.9, 28.1, 42.3), 10.4),
        _two_row((61.4, 75.6, 89.3, 103.5, 117.7, 131.9), 10.4),
    ]
    extras = [('console', -203, 9.8, 'CON', 15.7), ('usb', -188, 9.8, 'USB', 15.7),
              ('usbc', -203, -4.9, 'USB-C', -11.0), ('led-green', -183, -4.9, 'SYS', -11.0),
              ('led-off', -174, -4.9, 'ALM', -11.0)]
    sku = _rack('juniper-ex4400-48p', 'juniper', 441.7, 43.7, 399, 'EX4400-48P',
                [('rj45', groups[0], 0), ('rj45', groups[1], 12), ('rj45', groups[2], 24), ('rj45', groups[3], 36)],
                logo_x=-205, strip=True, extras=extras, notes=[_divider(-184)])
    qsfp, mgmt = [(-137.8, 7.5), (-137.8, -7.5)], [(-182.5, 0)]
    psu = [(96.6, 0), (166.0, 0)]
    fans = [-99.0, 9.2]
    h = Hooks()
    for start, points in zip((0, 12, 24, 36), groups):
        h.run('front', 'rj45', 'eth', start + 1, points,
              [f'ge-0/0/{i}' for i in range(start, start + 12)], 'rj45', role='access', poe='poe-bt')
    h.run('rear', 'qsfp', 'qsfp', 49, qsfp, ('et-0/0/0', 'et-0/0/1'), 'sfp', role='uplink')
    h.port('rear', 'rj45', 'eth', 51, *mgmt[0], 'me0', 'rj45', role='mgmt')
    return _hooked(sku | {
        'screws': False, 'module_slots': [('em', 176, 0, 76, 34)],
        'rear_ports': {'qsfp': qsfp, 'rj45': mgmt}, 'rear_frus': {'psu': psu, 'fan': fans},
        'psu_wh': (83, 40.4), 'fan_wh': (41.8, 41.8), 'bay_depth': 14,
        'rear': [('text', 96.6, 7.5, 'PSU 1', 1.5, 'c', 'ink'), ('text', 166.0, 7.5, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', -99.0, 7.5, 'FAN 1', 1.3, 'c', 'ink'), ('text', 9.2, 7.5, 'FAN 2', 1.3, 'c', 'ink'),
                 ('text', -137.8, 15.2, 'QSFP28', 1.3, 'c', 'ink'), ('text', -182.5, 7.5, 'MGMT', 1.3, 'c', 'ink')]}, h)


def zte_5960_4m():
    # 2U, 444 x 600 x 88.1 mm. Four sub-card bays, two SFP+ management cages, console; rear: two PSU bays, three fan trays.
    slots = [(f'sub{i + 1}', -84 + 85 * i, -2, 82, 70) for i in range(4)]
    mg = [(-200, -8), (-179, -8)]
    extras = [('console', -157, -8, 'CON', -15.0), ('led-green', -205, 14, 'PWR', 18), ('led-green', -190, 14, 'SYS', 18),
              ('led-off', -175, 14, 'ALM', 18)]
    brand = {'logo': (-214, 34, 5.4), 'title': (-214, 26.6, 2.4, 'l'), 'line': (-214, 22.6, -150)}
    fans = [10, 70, 130]
    return _rack('zte-zxr10-5960-4m-hc', 'zte', 444, 88.1, 600, 'ZXR10 5960-4M-HC', [
        ('sfp', mg, ['M1', 'M2'])], brand=brand, extras=extras) | {
        'screws': False, 'module_slots': slots, 
        'rear_frus': {'psu': [-160, -80]}, 'psu_wh': (70, 60), 'bay_depth': 14, 'fan_wh': (52, 60), 'fan_r': 22,
        'rear_parts': [('fan', x, 0) for x in fans], 'rear_anchors': [(f'fan_bay_{i}', x, 0) for i, x in enumerate(fans, 1)],
        'rear': [('text', -160, 34, 'PSU 1', 1.5, 'c', 'ink'), ('text', -80, 34, 'PSU 2', 1.5, 'c', 'ink')]
                + [('text', x, 34, f'FAN {i + 1}', 1.3, 'c', 'ink') for i, x in enumerate(fans)]}


def zte_5960_56qu():
    # 1RU, 442 x 440 x 43.6 mm. 48 x SFP28 + 8 x QSFP28 on the front; 2 x SFP+ and the management SFP drawn at the rear (placement UNVERIFIED).
    sfp, q = _grid(48, -206, pitch=13.9, gap_every=12, gap=3.0), _grid(8, 142, pitch=18.6)
    extras = [('led-green', 213, 8.2, 'PWR', 3.4), ('led-off', 213, -8.2, 'ALM', -13.6)]
    notes = [_divider(130), ('text', 170, 19.6, 'QSFP28', 1.4, 'c', 'ink_dim')]
    sku = _rack('zte-zxr10-5960-56qu-hc', 'zte', 442, 43.6, 440, 'ZXR10 5960-56QU-HC', [('sfp28', sfp, 1), ('qsfp', q, 49)],
                logo_x=-206, strip=True, extras=extras, notes=notes)
    return sku | {
        'screws': False, 'rear_ports': {'sfp': [(110, 0), (130, 0), (170, 0)]},
        'rear_frus': {'psu': [-170, -95], 'fan': [-30, 14]}, 'psu_wh': (68, 34), 'fan_wh': (38, 34), 'bay_depth': 14,
        'rear': [('text', -170, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', -95, 19.4, 'PSU 2', 1.5, 'c', 'ink'),
                 ('text', -30, 19.4, 'FAN 1', 1.3, 'c', 'ink'), ('text', 14, 19.4, 'FAN 2', 1.3, 'c', 'ink'),
                 ('text', 120, 12.4, 'XGE', 1.3, 'c', 'ink'), ('text', 170, 12.4, 'MGMT', 1.3, 'c', 'ink')]}


def zte_9904s():
    # 8U, 445 x 681 x 352.8 mm. Front card rows: LC1-4, MPU1-2 (half width), SFU1-4 (front, half width); rear: 4 PSU bays, 3 fan trays.
    slots = (_card_rows([f'lc{i}' for i in range(1, 5)], 0, 142, 53, 400, 50)
             + [('mpu1', -100, -62, 196, 36), ('mpu2', 100, -62, 196, 36)]
             + [(f'sfu{i + 1}', -150 + 100 * i, -103, 96, 36) for i in range(4)])
    brand = {'logo': (-190, -139, 8.0), 'title': (-190, -151, 3.0, 'l'), 'line': (-190, -158, 190)}
    fans = [-120, 0, 120]
    psus = [(-150, 100), (-50, 100), (50, 100), (150, 100)]
    return _rack('zte-zxr10-9904-s', 'zte', 445, 352.8, 681, 'ZXR10 9904-S', [], brand=brand) | {
        'screws': False, 'module_slots': slots, 
        'rear_frus': {'psu': psus}, 'psu_wh': (90, 60), 'bay_depth': 14, 'fan_wh': (110, 120), 'fan_r': 40,
        'rear_parts': [('fan', x, -60) for x in fans], 'rear_anchors': [(f'fan_bay_{i}', x, -60) for i, x in enumerate(fans, 1)],
        'rear': [('text', x, 136, f'PSU {i + 1}', 1.6, 'c', 'ink') for i, (x, _) in enumerate(psus)]
                + [('text', x, 3, f'FAN {i + 1}', 1.6, 'c', 'ink') for i, x in enumerate(fans)]}


def zte_9908():
    # 21U, 445 x 819 x 930.6 mm. Front card rows: LC1-8, MPU1-2, IMB1-2; rear: SFU1-8 bays, 8 PSU bays, 20 fan trays.
    slots = (_card_rows([f'lc{i}' for i in range(1, 9)], 0, 425, 63, 400, 60)
             + [('mpu1', -100, -72, 196, 44), ('mpu2', 100, -72, 196, 44),
                ('imb1', -100, -117, 196, 24), ('imb2', 100, -117, 196, 24)])
    brand = {'logo': (-190, -190, 10.0), 'title': (-190, -206, 4.0, 'l'), 'line': (-190, -214, 190)}
    sfu = [(f'sfu{i}', 0, 430 - 39 * (i - 1)) for i in range(1, 9)]
    psus = [(x, z) for z in (85, 20) for x in (-150, -50, 50, 150)]
    fans = [(x, -75 - 65 * r) for r in range(5) for x in (-150, -50, 50, 150)]
    return _rack('zte-zxr10-9908', 'zte', 445, 930.6, 819, 'ZXR10 9908', [], brand=brand) | {
        'screws': False, 'atlas_w': 640, 'module_slots': slots, 
        'rear_frus': {'psu': psus}, 'psu_wh': (90, 56), 'bay_depth': 14, 'fan_wh': (94, 58), 'fan_r': 24,
        'rear_parts': [('bay', 0, z, 400, 34) for _, _, z in sfu] + [('fan', x, z) for x, z in fans],
        'rear_anchors': [(f'slot_{sid}', x, z) for sid, x, z in sfu] + [(f'fan_bay_{i}', x, z) for i, (x, z) in enumerate(fans, 1)],
        'rear': [('text', -212, z, str(i + 1), 1.6, 'c', 'ink') for i, (_, _, z) in enumerate(sfu)]
                + [('text', 0, 122, 'PSU 1-8', 1.6, 'c', 'ink'), ('text', 0, -35, 'FAN 1-20', 1.6, 'c', 'ink')]}


def bdcom_gp3600():
    # 1U, 440 x 270 x 44 mm. 8 combo-PON cages, 8 x 10G SFP+ uplinks, 2 x QSFP28 uplinks; two power slots at the rear (hot-swap UNVERIFIED).
    pon, up, q = _grid(8, -150, pitch=14.2, rows=2), _grid(8, -80, pitch=14.2, rows=2), _grid(2, -5, pitch=20, rows=2)
    extras = [('console', -207, 8.2, 'CON', 15.7), ('led-green', -207, -8.2, 'PWR', -13.6), ('led-off', -199, -8.2, 'ALM', -13.6)]
    notes = [_divider(-182), ('text', -128, 19.6, 'PON', 1.4, 'c', 'ink_dim'), ('text', -58, 19.6, 'SFP+', 1.4, 'c', 'ink_dim'),
             ('text', -5, 19.6, 'QSFP28', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (140, 9.5, 5.4), 'title': (140, -3.5, 2.8, 'l'), 'line': (140, -8.5, 212)}
    return _rack('bdcom-gp3600-8cgp', 'bdcom', 440, 44, 270, 'GP3600-8CGP', [
        ('sfp', pon, 'P'), ('sfp', up, 'U'), ('qsfp', q, 'Q')], brand=brand, extras=extras, notes=notes) | {
        'screws': False, 'psu_wh': (68, 34), 'rear_parts': [('psu', -150, 0), ('psu', -70, 0)],
        'rear': [('text', -150, 19.4, 'PWR 1', 1.5, 'c', 'ink'), ('text', -70, 19.4, 'PWR 2', 1.5, 'c', 'ink'),
                 ('vents', 0, -16, 200, 16, 6, 3.0, 'slot')]}


def cdata_fd1700s():
    # 1U, 440 x 375 x 44 mm. 16 GPON SFP cages (2 rows of 8), 4 uplink SFP+; two PSU bays at the rear.
    g, up = _grid(16, -120, pitch=14.2, rows=2), _grid(4, 14, pitch=15.0, rows=2)
    extras = [('console', -207, 8.2, 'CON', 15.7), ('led-green', -207, -8.2, 'PWR', -13.6), ('led-off', -199, -8.2, 'ALM', -13.6)]
    notes = [_divider(-182), ('text', -60, 19.6, 'GPON', 1.4, 'c', 'ink_dim'), ('text', 21.5, 19.6, 'UPLINK', 1.4, 'c', 'ink_dim')]
    brand = {'logo': (110, 9.5, 5.4), 'title': (110, -3.5, 2.8, 'l'), 'line': (110, -8.5, 212)}
    return _rack('cdata-fd1700s', 'cdata', 440, 44, 375, 'FD1700S', [('sfp', g, 'G'), ('sfp', up, 'U')],
                 brand=brand, extras=extras, notes=notes) | {
        'screws': False, 'rear_frus': {'psu': [-150, -70]}, 'psu_wh': (68, 34), 'bay_depth': 14,
        'rear': [('text', -150, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', -70, 19.4, 'PSU 2', 1.5, 'c', 'ink'),
                 ('vents', 0, -16, 200, 16, 6, 3.0, 'slot')]}


def vsol_v5600x7():
    # 6RU, 442 x 299 x 266.7 mm. Slot map in datasheet order (1-4 service, 5-6 CSMU, 7-9 service, 10 expansion) drawn as a column of
    # card rows; slot 11 DC PSU and slot 12 fan tray at the rear. Row orientation is UNVERIFIED.
    ids = ['svc1', 'svc2', 'svc3', 'svc4', 'csmu1', 'csmu2', 'svc5', 'svc6', 'svc7', 'exp']
    slots = _card_rows(ids, 0, 100, 23, 380, 20)
    brand = {'logo': (-190, 121.5, 5.0), 'title': (-168, 121.5, 2.6, 'l'), 'line': None}
    return _rack('vsol-v5600x7', 'vsol', 442, 266.7, 299, 'V5600X7', [], brand=brand,
                 notes=[('text', -202, z, str(i + 1), 1.8, 'c', 'ink_dim') for i, (_, _, z, _, _) in enumerate(slots)]) | {
        'screws': False, 'module_slots': slots, 
        'rear_frus': {'psu': [-130]}, 'psu_wh': (110, 100), 'bay_depth': 14, 'fan_wh': (170, 100), 'fan_r': 40,
        'rear_parts': [('fan', 90, 0)], 'rear_anchors': [('fan_bay_1', 90, 0)],
        'rear': [('text', -130, 56, 'PWR 11', 1.6, 'c', 'ink'), ('text', 90, 56, 'FAN 12', 1.6, 'c', 'ink')]}


def extreme_slx9740():
    # 1RU, 450 x 640 x 43.1 mm. 40 x QSFP28 in two rows of 20. Extreme publishes the exact rear-FRU envelopes:
    # two 86.3 x 40.1 mm PSU faces and six 40.1 x 40.1 mm fan faces. The 4 mm service gaps below are authored.
    q = _grid(40, -197, pitch=20.4, rows=2)
    sku = _rack('extreme-slx-9740-40c', 'extreme', 450, 43.1, 640, 'SLX 9740-40C', [('qsfp', q, 1)], logo_x=-197, strip=True)
    fans = [-19.95 + 44.1 * i for i in range(6)]
    return sku | {
        'screws': False, 'rear_frus': {'psu': [-177.45, -87.15], 'fan': fans},
        'psu_wh': (86.3, 40.1), 'fan_wh': (40.1, 40.1), 'bay_depth': 14,
        'rear': [('text', -177.45, 19.4, 'PSU 1', 1.5, 'c', 'ink'), ('text', -87.15, 19.4, 'PSU 2', 1.5, 'c', 'ink')]
                + [('text', x, 19.4, f'FAN {i + 1}', 1.2, 'c', 'ink') for i, x in enumerate(fans)]}


def cyberpower_pdu81105():
    # 0U, 56 x 48 x 1665 mm. 21 x C13 + 3 x C19 switched and metered outlets on the front, two 20 A bank breakers; the fixed input cord is not modelled.
    c13 = [('c13', 0, 735 - 33 * i) for i in range(21)]
    # S4 hooks (preview): outlet_01-21 = C13, outlet_22-24 = C19 (pack order); the fixed input cord is not modelled, so no inlet_ node.
    h = Hooks()
    for i, (kind, x, z) in enumerate(c13 + [('c19', 0, 20 - 40 * i) for i in range(3)]):
        h.items.append({'t': 'empty', 'name': f'outlet_{i + 1:02d}', 'plane': 'front', 'x': x, 'z': z,
                        'extras': {'type': f'iec-{kind}', 'ordinal': i + 1}})
    return _pwr('cyberpower-pdu81105', 'cyberpower', 56, 1665, 48, None, None, (-26, 785, 6), atlas_w=128,
                fparts=c13 + [('c19', 0, 20 - 40 * i) for i in range(3)] + [('brk', 0, -140, 14, 22), ('brk', 0, -180, 14, 22)]
                + [('led', 20, 735 - 33 * i, 'led-green') for i in range(0, 21, 5)]) | {'hooks': h.items}


def delta_dps2900b():
    # Delta's official CellD 100 gallery verifies the 2U arrangement: ORIONtouch
    # controller at upper left, three vertical pairs of BF/F breakers across the
    # upper row, and three DPR 2900B rectifiers across the lower row.  The fact
    # sheet allows either 12 small load breakers or 4 large load breakers; the
    # gallery is explicitly the 4-load + 2-battery visual configuration below.
    return _pwr('delta-dps2900b', 'delta', 444, 86.8, 323, None, None, (-205, 31, 5.2),
                rear=[('vents', -200, -34, 200, 20, 7, 3.2, 'slot')],
                fparts=_rect_bays((-143, -13, 117), -21.0, 125.5, 41.0, 80.0),
                upper_parts=[('lcd', -174, 21.0, 70, 32, 3)]
                + [('brk', x, z, 27, 16, True) for x in (-92, 18, 128) for z in (30, 12)])


def _eaton(prefix, model, sub, outlets, inlet, W, H, L, ebm=None, card=False, logo=(-205, 26, 6), rear_extra=()):
    """Verified Eaton envelopes/inventories with authored connector offsets.

    The dedicated Blender builders draw the family-specific 5PX/9PX fascia;
    this data keeps the rear inventory, removable card anchor and EBM anchors
    shared with the texture/provenance pipeline. Rear offsets are scaled from
    the corresponding Eaton product-gallery rear photograph and remain visual
    cues rather than vendor mechanical-drawing coordinates.
    """
    rparts = outlets + inlet + list(rear_extra) + [('screw', W / 2 - 12, -H / 2 + 9)]
    if card:
        rparts.append(('bay', 'card1', -52, 0, 62, 44, 30))
    # Source coordinates above are authored as the operator sees the rear.
    # The model's rear plane is viewed through +Y, which mirrors world X.
    def mirror_rear(part):
        kind, *values = part
        if kind in ('bay', 'anchor'):
            return (kind, values[0], -values[1], *values[2:])
        return (kind, -values[0], *values[1:])

    rparts = [mirror_rear(part) for part in rparts]
    sku = _pwr(prefix, 'eaton', W, H, L, model, sub, logo,
               front=[('frame', -W / 2 + 4, -H / 2 + 4, W / 2 - 4, H / 2 - 4, .45, 'ink_dim')],
               rear=[('text', -165, 36, 'OUTPUT', 1.5, 'c', 'ink')],
               fparts=[], rparts=rparts, **({'ebm': ebm} if ebm else {}))
    return sku | {'atlas_w': 4096}


def eaton_5px1500():
    # Eaton 5PX G2 advanced guide: 448 x 438 x 85.5 mm (D x W x H).
    # 5PX1500RTNG2 gallery: fixed 5-15P input, eight 5-15R outputs and the
    # pre-installed network-card area on the rear.
    return _eaton('eaton-5px1500', None, None,
                  [('n515', x, z) for z in (18, -18) for x in (112, 142, 172, 202)],
                  [('boot', -205, 0, 8.5, 20.0)], 438, 85.5, 448,
                  card=True, logo=(-190, 10, 8),
                  rear_extra=[('redsock', 37, -11, 27, 23), ('sock', 38, 21, 24, 12),
                              ('brk', 82, 0, 12, 20)])


def eaton_9px3000irt2u():
    c13 = [(x, z) for z in (20, -20) for x in (128, 154, 180, 206)]
    c19 = [(88, 20), (88, -20)]
    sku = _eaton('eaton-9px3000irt2u', None, None,
                 [('c13', x, z) for x, z in c13] + [('c19', x, z) for x, z in c19],
                 [('c20', -202, 0)], 440, 86.5, 605, ebm=(2, 2, 4), card=True,
                 logo=(132, 8, 9),
                 rear_extra=[('redsock', 30, -8, 28, 24), ('sock', 29, 22, 24, 12)])
    # Hooks: the pack lists no network ports (the NMC lives in the card module), so there are no port_/led_p nodes. Power connectors
    # are emitted as `outlet_NN` (8 x C13 then 2 x C19, V counts) and `inlet_1` (C20) on the rear plane in the operator's view of the rear
    # (x mirrored like the drawn parts); the front LCD is `scr_main` (size = drawn bezel window). The five hard keys have no V function
    # mapping, so no `btn_` nodes are emitted rather than dead or wrongly-mapped controls.
    h = Hooks()
    for i, (kind, (x, z)) in enumerate([('c13', p) for p in c13] + [('c19', p) for p in c19]):
        h.items.append({'t': 'empty', 'name': f'outlet_{i + 1:02d}', 'plane': 'rear', 'x': -x, 'z': z,
                        'extras': {'type': f'iec-{kind}', 'ordinal': i + 1}})
    h.items.append({'t': 'empty', 'name': 'inlet_1', 'plane': 'rear', 'x': 202, 'z': 0, 'extras': {'type': 'iec-c20', 'ordinal': 1}})
    h.items.append({'t': 'empty', 'name': 'scr_main', 'plane': 'front', 'x': 0, 'z': 7.0,
                    'extras': {'kind': 'lcm', 'px': [128, 64], 'w_mm': 55.0, 'h_mm': 31.0}})
    return sku | {'hooks': h.items}


def eaton_9px3000rt():
    # Eaton 9PX 1-3 kVA guide: 605 x 440 x 86.5 mm (D x W x H).
    return _eaton('eaton-9px3000rt', None, None,
                  [('n520', x, z) for z in (18, -18) for x in (118, 158, 198)]
                  + [('l530', 68, 0)], [('boot', -207, 0, 8.5, 20.0)],
                  440, 86.5, 605, ebm=(2, 2, 4), card=True, logo=(132, 8, 9),
                  rear_extra=[('redsock', 27, -8, 28, 24), ('sock', 27, 22, 24, 12)])


def vertiv_geist_vp8886():
    # 0U, 51 x 58 x 1829 mm. 30 x C13 (5 per bank) + 12 x C19 (2 per bank) behind six 16 A breakers; bank order is UNVERIFIED.
    parts = []
    for b in range(6):
        z0 = 790 - 270 * b
        parts += ([('c13', 0, z0 - 30 * k) for k in range(5)] + [('c19', 0, z0 - 160), ('c19', 0, z0 - 195)]
                  + [('brk', 0, z0 - 235, 14, 20)])
    return _pwr('vertiv-geist-vp8886', 'vertiv', 51, 1829, 58, None, None, (-24, 880, 5.6), atlas_w=128, fparts=parts)


SKUS.update({
    'ale-os6560': ale_os6560, 'juniper-ex4400': juniper_ex4400, 'zte-5960-4m': zte_5960_4m, 'zte-5960-56qu': zte_5960_56qu,
    'zte-9904s': zte_9904s, 'zte-9908': zte_9908, 'bdcom-gp3600': bdcom_gp3600, 'cdata-fd1700s': cdata_fd1700s,
    'vsol-v5600x7': vsol_v5600x7, 'extreme-slx9740': extreme_slx9740, 'cyberpower-pdu81105': cyberpower_pdu81105,
    'delta-dps2900b': delta_dps2900b, 'eaton-5px1500': eaton_5px1500, 'eaton-9px3000irt2u': eaton_9px3000irt2u,
    'eaton-9px3000rt': eaton_9px3000rt, 'vertiv-geist-vp8886': vertiv_geist_vp8886,
})

def _real_vents(fn):
    """Rear perforation is cut by the builder (`fx.vent_field`), not painted: it moves from the art to `rear_vents`."""
    def build():
        sku = fn()
        return sku | {'rear': [i for i in sku['rear'] if i[0] != 'vents'], 'rear_vents': [i[1:] for i in sku['rear'] if i[0] == 'vents'] + list(sku.get('rear_vents', ()))}
    return build


SKUS = {k: _real_vents(_auto_silk(f)) for k, f in SKUS.items()}  # after every SKUS.update above


# ---------------------------------------------------------------------------
# What the catalogue says about the device a model stands for.
# ---------------------------------------------------------------------------
def pack_device(glb):
    """The pack entry whose bundle names this model ('brands/<vendor>/<file>.glb'), or None."""
    root = os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'network', 'devices')
    for path in sorted(glob.glob(os.path.join(root, 'bundles', '*.json'))):
        with open(path, encoding='utf-8') as f:
            devices = (json.load(f).get('assets') or {}).get('devices') or {}
        for key, asset in devices.items():
            if asset['glb'] == '/3d/' + glb.replace(os.sep, '/'):
                pack, dev_id = key.split(':')
                for part in glob.glob(os.path.join(root, 'packs', pack, 'devices', '*.json')):
                    with open(part, encoding='utf-8') as f:
                        for dev in json.load(f)['devices']:
                            if dev['id'] == dev_id:
                                return dev
    return None


def pack_ports(dev):
    """(interface name, port type, role) of every interface, in pack order."""
    out = []
    for p in dev.get('ports') or []:
        base = p.get('base', 1)
        out += [(p['pattern'].format(n=base + i), p['type'], p.get('role') or '') for i in range(p.get('count', 1))]
    return out


def connectors(ifname, ptype, role):
    """Which drawn connectors can be this interface, the most likely first."""
    if 'console' in (ptype, role) or 'console' in ifname:
        return ('console', 'rj45', 'micro-usb')
    if ptype == 'usb' or 'usb' in ifname:
        return ('usb-a', 'usb-c', 'micro-usb')
    return {'eth': ('rj45',), 'voice': ('rj11',), 'gpon': ('sc-apc', 'sfp'), 'qsfp': ('qsfp',)}.get(ptype, ('sfp',))

# RC4 round-2 renders: painted steel, powder coat and plastic are not metal. Every skin's shell/face finish is matte and
# non-metallic (bare metal stays in the palette swatches: nickel, ears, screws), so dark plastics no longer wash out.
for _skin in SKINS.values():
    _skin['shell_metal'] = min(_skin.get('shell_metal', 0), .06)
    _skin['face_metal'] = min(_skin.get('face_metal', 0), .06)
    _skin['shell_rough'] = max(_skin.get('shell_rough', .6), .62)
    _skin['face_rough'] = max(_skin.get('face_rough', .5), .55)
