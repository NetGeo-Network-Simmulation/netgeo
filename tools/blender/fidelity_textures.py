"""Draws the fidelity textures (generated locally, not committed): palette atlas + one face atlas per SKU.

Run with a normal Python that has Pillow and numpy (Blender's bundled Python
has no Pillow):  python tools/blender/fidelity_textures.py [sku ...]
Output: tools/blender/textures/*.png (git-ignored: regenerate locally with this
script before `run_blender.py build`). Everything is drawn from scratch: vector logos, silkscreen
and perforation are hand-coded shapes, NO vendor photo or artwork is read or
embedded. Logos are re-drawings flagged `trademark_pending` in the manifest.
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fidelity_spec as spec

OUT = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'textures')
SS = 2  # supersampling factor for anti-aliasing
FONTS = {'arialbd': ('arialbd.ttf', 'DejaVuSans-Bold.ttf'), 'arial': ('arial.ttf', 'DejaVuSans.ttf')}


def font(name, px):
    for candidate in FONTS[name]:
        try:
            return ImageFont.truetype(candidate, max(4, round(px)))
        except OSError:
            continue
    return ImageFont.load_default()


def palette():
    """Three tiny images: base colour, occlusion/roughness/metal (glTF ORM) and emissive."""
    cell = 8
    size = (spec.PAL_COLS * cell, spec.PAL_ROWS * cell)
    color, orm, emit = (Image.new('RGB', size) for _ in range(3))
    for i, (_, (rgb, rough, metal, glow)) in enumerate(spec.PALETTE.items()):
        box = ((i % spec.PAL_COLS) * cell, (i // spec.PAL_COLS) * cell)
        rect = (*box, box[0] + cell - 1, box[1] + cell - 1)
        ImageDraw.Draw(color).rectangle(rect, rgb)
        ImageDraw.Draw(orm).rectangle(rect, (255, round(rough * 255), round(metal * 255)))
        ImageDraw.Draw(emit).rectangle(rect, glow or (0, 0, 0))
    for name, img in (('color', color), ('orm', orm), ('emit', emit)):
        img.save(os.path.join(OUT, f'palette-{name}.png'), optimize=True)


class Plate:
    """One region of a SKU atlas, drawn in millimetres at SS x resolution."""

    def __init__(self, sku, region, base, brushed, mirror=False):
        x, y, w, h = spec.atlas(sku)[region]
        self.sku, self.region, self.mirror, self.box = sku, region, mirror, (x, y, w, h)
        self.w_mm = sku['W']
        self.h_mm = sku['L'] if region == 'top' else sku['H']
        self.k = w * SS / self.w_mm              # px per mm
        arr = np.zeros((h * SS, w * SS, 3), np.float32) + np.array(base, np.float32)
        if brushed:                              # horizontal brushed-metal streaks, row-constant so PNG stays small
            rng = np.random.default_rng(7 if region == 'front' else 11)
            streak = np.convolve(rng.normal(0, 1, h * SS), np.ones(3) / 3, 'same')
            arr *= (1 + brushed * streak)[:, None, None]
        self.img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), 'RGB')
        self.d = ImageDraw.Draw(self.img)

    def px(self, x, z):
        W, H = self.img.size
        if self.region == 'top':
            return (x + self.w_mm / 2) * self.k, (self.h_mm / 2 - z) * self.k
        sx = -x if self.mirror else x
        return W / 2 + sx * self.k, H / 2 - z * self.k

    def text(self, x, z, s, size, anchor, color, face='arialbd'):
        px, py = self.px(x, z)
        self.d.text((px, py), s, font=font(face, size * self.k / .72), fill=color,
                    anchor={'l': 'lm', 'c': 'mm', 'r': 'rm'}[anchor] if not self.mirror else {'l': 'rm', 'c': 'mm', 'r': 'lm'}[anchor])

    def line(self, x0, z0, x1, z1, w, color):
        self.d.line([*self.px(x0, z0), *self.px(x1, z1)], fill=color, width=max(1, round(w * self.k)))

    def rect(self, x0, z0, x1, z1, color, outline=None, w=.3):
        (ax, ay), (bx, by) = self.px(x0, z0), self.px(x1, z1)
        self.d.rectangle([min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)], fill=color, outline=outline,
                         width=max(1, round(w * self.k)))

    def hole(self, x, z, rx, rz, rim):
        """A perforation: dark opening with a thin lit lower rim so it reads as a hole in sheet metal."""
        px, py = self.px(x, z)
        a, b = rx * self.k, rz * self.k
        r = max(1.0, .18 * self.k)
        self.d.rounded_rectangle([px - a, py - b + r * .4, px + a, py + b + r * .4], radius=min(a, b), fill=rim)
        self.d.rounded_rectangle([px - a, py - b, px + a, py + b], radius=min(a, b), fill=(9, 10, 11))

    def ring(self, x, z, r, w, color):
        px, py = self.px(x, z)
        self.d.ellipse([px - r * self.k, py - r * self.k, px + r * self.k, py + r * self.k], outline=color,
                       width=max(1, round(w * self.k)))

    def vents(self, x0, z0, x1, z1, pitch, d, kind, rim):
        row = 0
        z = z0 + pitch / 2
        while z < z1:
            x = x0 + pitch / 2 + (pitch / 2 if row % 2 else 0)
            while x < x1 - pitch / 4:
                if kind == 'hex':
                    self.hole(x, z, d / 2, d / 2, rim)
                else:
                    self.hole(x, z, d * 1.4, d * .28, rim)
                x += pitch * (1 if kind == 'hex' else 3.4)
            z += pitch * (.87 if kind == 'hex' else 1)
            row += 1

    def draw(self, items, skin, colors):
        rim = tuple(min(255, c + 70) for c in colors['face'])
        for it in items:
            kind, a = it[0], it[1:]
            if kind == 'text':
                self.text(a[0], a[1], a[2], a[3], a[4], colors[a[5]])
            elif kind == 'line':
                self.line(*a[:5], colors[a[5]])
            elif kind == 'rect':
                self.rect(*a[:4], colors[a[4]])
            elif kind == 'frame':
                self.rect(*a[:4], None, colors[a[5]], a[4])
            elif kind == 'slit':
                self.rect(a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2, (10, 24, 16))
            elif kind == 'vents':
                self.vents(*a[:4], a[4], a[5], a[6], rim)
            elif kind == 'ring':
                self.ring(a[0], a[1], a[2], a[3], colors[a[4]])

    def bake_ao(self, anchors, pw=13.0, ph=10.0):
        """Baked AO + edge wear in the face atlas itself (no extra texture or draw call): soft occlusion halo around every
        connector footprint, darker plate rim, and a thin lit edge-wear line on the very border."""
        from PIL import ImageFilter
        W, H = self.img.size
        occ = Image.new('L', (W, H), 0)
        d = ImageDraw.Draw(occ)
        for x, z in anchors:
            px, py = self.px(x, z)
            d.rectangle([px - pw / 2 * self.k, py - ph / 2 * self.k, px + pw / 2 * self.k, py + ph / 2 * self.k], fill=255)
        occ = occ.filter(ImageFilter.GaussianBlur(max(1.0, 1.6 * self.k)))
        rim = Image.new('L', (W, H), 0)
        ImageDraw.Draw(rim).rectangle([0, 0, W - 1, H - 1], outline=255, width=max(1, round(1.6 * self.k)))
        rim = rim.filter(ImageFilter.GaussianBlur(max(1.0, 1.4 * self.k)))
        a = np.asarray(self.img).astype(np.float32)
        shade = 1 - .16 * np.asarray(occ, np.float32) / 255 - .12 * np.asarray(rim, np.float32) / 255
        a *= shade[..., None]
        wear = np.zeros((H, W), np.float32)
        t = max(1, round(.35 * self.k))
        wear[:t, :] = wear[-t:, :] = wear[:, :t] = wear[:, -t:] = 1
        a += wear[..., None] * 14
        self.img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'RGB')
        self.d = ImageDraw.Draw(self.img)

    def paste(self, atlas_img):
        x, y, w, h = self.box
        atlas_img.paste(self.img.resize((w, h), Image.LANCZOS), (x, y))


def face_atlas(sku):
    skin = spec.SKINS[sku['skin']]
    colors = {'ink': skin['ink'], 'ink_dim': skin['ink_dim'], 'accent': skin['accent'],
              'ink_dark': (24, 24, 26), 'sticker': spec.PALETTE['sticker'][0],
              'face': skin['face'], 'face_inset': tuple(round(c * .72) for c in skin['face']),
              'card': tuple(min(255, c + 20) for c in skin['face'])}
    atlas = spec.atlas(sku)
    img = Image.new('RGB', atlas['size'], skin['face'])
    draw = ImageDraw.Draw(img)
    for region, base in (('front', skin['face']), ('rear', skin['rear']), ('top', skin['top'])):
        x, y, w, h = atlas[region]
        draw.rectangle((max(0, x - spec.ATLAS_PAD // 2), y - spec.ATLAS_PAD, atlas['size'][0] - 1, y + h + spec.ATLAS_PAD - 1), fill=base)
    for region, base, mirror in (('front', skin['face'], False), ('rear', skin['rear'], True), ('top', skin['top'], False)):
        plate = Plate(sku, region, base, skin['brushed'] if region != 'top' else 0, mirror)
        plate.draw(sku[region], skin, colors)
        if region == 'front':
            plate.bake_ao([(x, z) for v in sku.get('ports', {}).values() for x, z in v] + list(sku.get('eth', [])) + list(sku.get('sfp', []))
                          + [(b[1], b[2]) for b in sku.get('bays', ())] + [(e[1], e[2]) for e in sku.get('extras', ()) if e[0] in ('rj45', 'rj45n', 'console', 'usb', 'sfp')])
        plate.paste(img)
    img.save(os.path.join(OUT, f"{sku['prefix']}-face.png"), compress_level=1)  # a build embeds it and glb_webp.py packs it for good
    print('wrote', sku['prefix'], img.size)


def wordmark(draw, parts, size, cy=128, face='arialbd'):
    """Centre a run of differently coloured text pieces on the 1024 px logo canvas."""
    f = font(face, size)
    widths = [draw.textlength(text, font=f) for text, _ in parts]
    x = 512 - sum(widths) / 2
    for (text, color), width in zip(parts, widths):
        draw.text((x, cy), text, font=f, fill=color, anchor='lm')
        x += width


def logo_texture(sku):
    """Render a transparent, hand-drawn vendor mark for a separately togglable mesh."""
    skin = spec.SKINS[sku['skin']]
    name = skin['logo']
    # MikroTik / Ubiquiti ink is dark, so the mark carries a backing in the face colour (it would vanish on the logo recess).
    image = Image.new('RGBA', (1024, 256), (*skin['face'], 255) if name in ('mikrotik', 'ubiquiti', 'fortinet', 'paloalto', 'aruba') or skin.get('logo_backing') else (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    accent = (*skin['accent'], 255)
    ink = (*skin['ink'], 255)
    if name == 'cisco':
        heights = (.42, .66, 1, .66, .50, .66, 1, .66, .42)
        for i, height in enumerate(heights):
            x = 245 + i * 64
            draw.rounded_rectangle((x, 18 + 100 * (1 - height), x + 26, 118), radius=13, fill=accent)
        draw.text((512, 194), 'CISCO', font=font('arialbd', 86), fill=accent, anchor='mm')
    elif name == 'mikrotik':
        draw.rectangle((35, 45, 165, 175), fill=accent)
        draw.text((100, 112), 'M', font=font('arialbd', 105), fill=(255, 255, 255, 255), anchor='mm')
        draw.text((195, 112), 'MikroTik', font=font('arialbd', 116), fill=ink, anchor='lm')
    elif name == 'arista':
        draw.text((512, 128), 'arista', font=font('arialbd', 132), fill=ink, anchor='mm')
    elif name == 'juniper':
        draw.text((55, 128), 'JUNIPER', font=font('arialbd', 118), fill=ink, anchor='lm')
        draw.rectangle((625, 54, 650, 198), fill=accent)
        draw.rectangle((670, 78, 695, 174), fill=accent)
    elif name == 'huawei':
        draw.text((512, 128), 'HUAWEI', font=font('arialbd', 122), fill=accent, anchor='mm')
    elif name == 'nokia':
        draw.text((512, 128), 'NOKIA', font=font('arialbd', 124), fill=accent, anchor='mm')
    elif name == 'dzs':
        draw.text((512, 128), 'DZS', font=font('arialbd', 164), fill=ink, anchor='mm')
    elif name == 'zte':
        draw.text((512, 128), 'ZTE', font=font('arialbd', 132), fill=accent, anchor='mm')
    elif name == 'fortinet':
        for row in range(3):
            for col in range(3):
                if (row + col) % 2 == 0 or row == 0:
                    draw.rectangle((70 + col * 52, 62 + row * 44, 70 + col * 52 + 44, 62 + row * 44 + 38), fill=accent)
        draw.text((260, 128), 'FORTINET', font=font('arialbd', 112), fill=ink, anchor='lm')
    elif name == 'paloalto':
        draw.text((512, 100), 'paloalto', font=font('arialbd', 120), fill=ink, anchor='mm')
        draw.rectangle((330, 176, 694, 186), fill=accent)
        draw.text((512, 218), 'NETWORKS', font=font('arialbd', 44), fill=ink, anchor='mm')
    elif name == 'ubiquiti':
        draw.ellipse((70, 56, 200, 186), outline=accent, width=12)
        draw.text((135, 124), 'U', font=font('arialbd', 84), fill=accent, anchor='mm')
        draw.text((235, 128), 'UBIQUITI', font=font('arialbd', 112), fill=(24, 28, 34, 255), anchor='lm')
    elif name == 'aruba':
        draw.text((512, 118), 'aruba', font=font('arialbd', 150), fill=ink, anchor='mm')
        draw.rectangle((300, 206, 724, 220), fill=accent)
    elif name == 'ruckus':
        wordmark(draw, (('RUCKUS', accent),), 156, cy=112)
        draw.rectangle((300, 196, 724, 210), fill=accent)
    elif name == 'tplink':
        wordmark(draw, (('TP-', accent), ('Link', ink)), 170)
    elif name == 'netgear':
        wordmark(draw, (('NETGEAR', ink),), 150)
        draw.rectangle((330, 206, 694, 216), fill=accent)
    elif name == 'dlink':
        wordmark(draw, (('D-', accent), ('Link', ink)), 170)
    elif name == 'zyxel':
        wordmark(draw, (('ZYXEL', accent),), 170)
    elif name == 'h3c':
        wordmark(draw, (('H3C', accent),), 200)
    elif name == 'allied':
        wordmark(draw, (('Allied ', ink), ('Telesis', accent)), 118)
    elif name == 'fs':
        wordmark(draw, (('FS', accent), ('.COM', ink)), 176)
    elif name == 'moxa':
        wordmark(draw, (('MOXA', accent),), 190)
    elif name == 'apc':
        wordmark(draw, (('APC', accent),), 190)
    elif name == 'vertiv':
        wordmark(draw, (('VERTIV', accent),), 150)
    elif name == 'cyberpower':
        wordmark(draw, (('Cyber', ink), ('Power', accent)), 150)
    elif name == 'raritan':
        wordmark(draw, (('raritan', accent),), 150)
    elif name == 'hpe':
        wordmark(draw, (('HPE', accent),), 190)
    elif name == 'delta':
        wordmark(draw, (('DELTA', accent),), 170)
    elif name in ('ale', 'bdcom', 'cdata', 'vsol', 'eaton', 'extreme'):
        wordmark(draw, ((dict(ale='ALE', bdcom='BDCOM', cdata='C-DATA', vsol='V-SOL', eaton='EATON', extreme='extreme')[name], accent),),
                 150 if name == 'extreme' else 170)
    else:
        draw.text((512, 128), name.upper(), font=font('arialbd', 118), fill=accent, anchor='mm')
    image.save(os.path.join(OUT, f"{sku['prefix']}-logo.png"), optimize=True)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    palette()
    for key, build in spec.SKUS.items():
        if len(sys.argv) < 2 or key in sys.argv[1:]:
            sku = build()
            face_atlas(sku)
            if spec.SKINS[sku['skin']]['logo']:
                logo_texture(sku)
