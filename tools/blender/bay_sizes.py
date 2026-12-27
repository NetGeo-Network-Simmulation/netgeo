"""Write frontend/src/lib/three/bays.json: the opening of every module bay, [width, height] in mm, per chassis model.

The figures are the ones the Blender builders cut the bays with (fidelity_spec.py), so outlines, covers and modules agree.
No Blender needed:  python tools/blender/bay_sizes.py [--check]
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import fidelity_spec as spec  # noqa: E402

OUT = os.path.join(HERE, '..', '..', 'frontend', 'src', 'lib', 'three', 'bays.json')


#: chassis whose builder places its bays by hand: the openings as that builder cuts them (fidelity_devices.py)
BY_HAND = {
    'c9300': {**{f'psu{i}': (82.5, 40.1) for i in (1, 2)}, **{f'fan{i}': (43.9, 41.1) for i in (1, 2, 3)}, 'nm': (69.0, 36.0)},
    'asr9006': {**{f'psu{i}': (100.0, 30.0) for i in range(1, 5)}, **{f'fan{i}': (130.0, 82.0) for i in (1, 2)}},
    'qfx5120': {**{f'psu{i}': (68.0, 34.0) for i in (1, 2)}, **{f'fan{i}': (40.0, 34.0) for i in range(1, 6)}},
}


def files():
    """Builder key -> model file, read from the BUILDERS table (importing it needs bpy)."""
    text = open(os.path.join(HERE, 'fidelity_devices.py'), encoding='utf-8').read()
    return {k: f'{b}/{f[:-4]}' for k, b, f in re.findall(r"'([\w-]+)': \([^\n]*?os\.path\.join\('brands', '([\w-]+)', '([\w.-]+\.glb)'\)", text)}


def families():
    """Model file -> the names the app knows that chassis by, from the app's own table and the pack manifests."""
    root = os.path.join(HERE, '..', '..')
    text = open(os.path.join(root, 'frontend', 'src', 'lib', 'three', 'bootAssets.ts'), encoding='utf-8').read()
    pairs = dict(re.findall(r"'(chassis-[\w.-]+)'\s*:\s*\{\s*body:\s*'([^']+\.glb)'", text))
    for path in sorted(glob.glob(os.path.join(root, 'network', 'devices', 'packs', '*', 'manifest.json'))):
        for name, asset in (json.load(open(path, encoding='utf-8')).get('assets') or {}).items():
            if isinstance(asset, dict) and 'body' in asset:
                pairs.setdefault(name, asset['body'])
    out = {}
    for name, body in pairs.items():
        if '/brands/' in body:
            out.setdefault(body.split('/brands/')[1][:-4], []).append(name)
    return out


def bays(sku):
    """slot -> [w, h] of the opening, plus the size a board is drawn at where the chassis scales its boards to the slot.
    `_dc`: the DC jack of a desk unit on its rear, x and height."""
    out = dict(BY_HAND.get(sku['_key'], {}))
    frus = sku.get('rear_frus') or {}
    for i, _ in enumerate(frus.get('psu', ()), 1):
        out[f'psu{i}'] = sku.get('psu_wh', (68, 34))
    for i, _ in enumerate(frus.get('fan', ()), 1):
        out[f'fan{i}'] = sku.get('fan_wh', (sku.get('fan_width', 44), 34))
    for i, (kind, *_xz, w, h) in enumerate(sku.get('front_frus_list', ())):
        out[f'{kind}{1 + sum(1 for q in sku["front_frus_list"][:i] if q[0] == kind)}'] = (w, h)
    for slot, _x, _z, w, h in sku.get('module_slots', ()):
        base = sku.get('module_bases', {}).get(slot, sku.get('module_base', (w, h)))
        out[slot] = (w, h) if tuple(base) == (w, h) else (w, h, *base)
    for slot, _x, _z, w, h in sku.get('rear_slots', ()):
        out[slot] = (w, h)
    for name, *_ in sku.get('rear_anchors') or ():  # bays the builder only marks
        m = re.match(r'(psu|fan)_bay_(\d+)$', name)
        if m and sku.get(f'{m[1]}_wh'):
            out.setdefault(m[1] + m[2], sku[f'{m[1]}_wh'])
    for kind, x, z, *_ in sku.get('rear_parts', ()):
        if kind == 'dc' and '_dc' not in out:
            out['_dc'] = (x, z)
    return {k: [round(float(a), 1) for a in v] for k, v in sorted(out.items())}


def main():
    where, names = files(), families()
    table = {name: b for k, build in sorted(spec.SKUS.items()) if k in where and (b := bays(build() | {'_key': k})) for name in names.get(where[k], ())}
    text = json.dumps(table, indent=1, sort_keys=True)
    text = re.sub(r'\[[^\[\]{}]*\]', lambda m: re.sub(r'\s+', ' ', m[0]).replace('[ ', '[').replace(' ]', ']'), text) + '\n'
    if '--check' in sys.argv:
        ok = os.path.exists(OUT) and open(OUT, encoding='utf-8').read() == text
        print('bays.json is current' if ok else 'STALE bays.json: run python tools/blender/bay_sizes.py')
        return 0 if ok else 1
    open(OUT, 'w', encoding='utf-8', newline='\n').write(text)
    print(len(table), 'chassis')
    return 0


if __name__ == '__main__':
    sys.exit(main())
