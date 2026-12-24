"""Write frontend/src/lib/three/autoAnchors.ts: where each chassis model draws its ports, in the order of its pack ports.

For the models that carry neither `port_NNN` hooks nor a hand table. Every builder runs once in Blender with its socket functions
recorded and nothing exported; the recorded sockets are then handed to the pack's port groups kind by kind, in drawing order.
A model that draws fewer sockets of a kind than its pack lists is left out (the viewer keeps the catalog layout for it).

  python tools/blender/run_blender.py script tools/blender/port_anchors.py
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(os.path.dirname(HERE))
import build_assets as ba
import fidelity as fx
import fidelity_devices as fd

SEEN = []
DEPTH = [0]  # a cage built from another socket function counts once


def record(module, name, kind):
    inner = getattr(module, name)

    def wrapped(p, x, z, *args, **kw):
        k = 'qsfp' if kind == 'sfp' and kw.get('quad') else kind
        w, h = {'rj45': (11.9, 9.1), 'cons': (11.9, 9.1), 'sfp': (13.4, 8.5), 'qsfp': (18.4, 8.6), 'pon': (9.8, 9.8)}[k]
        if not DEPTH[0]:
            SEEN.append((k, x / 1000, z / 1000, w / 1000, h / 1000, -p.y / 1000 if p.side > 0 else None))
        DEPTH[0] += 1
        try:
            return inner(p, x, z, *args, **kw)
        finally:
            DEPTH[0] -= 1
    setattr(module, name, wrapped)


def record_cavity():
    inner = ba.cavity

    def wrapped(prefix, name, edge, side, x, z, width, height, kind='rj45', *args, **kw):
        k = {'lc': 'pon', 'sc': 'pon', 'console': 'cons'}.get(kind, kind)
        if k == 'sfp' and width > 0.0165:
            k = 'qsfp'
        if 'console' in name:
            k = 'cons'
        SEEN.append((k, x, z, width, height, -edge if side < 0 else None))
        return inner(prefix, name, edge, side, x, z, width, height, kind, *args, **kw)
    ba.cavity = wrapped


CLASS = {'eth': ('rj45',), 'voice': ('rj45',), 'sfp': ('sfp',), 'sfp+': ('sfp',), 'sfp28': ('sfp',), 'qsfp': ('qsfp',),
         'gpon': ('pon', 'sfp'), 'fiber-port': ('pon',), 'lc': ('pon',)}


def anchors(ports, seen):
    pools = {}
    for s in seen:
        pools.setdefault(s[0], []).append(s)
    out = []
    for port in ports:
        kinds = CLASS.get(port.get('type'))
        if not kinds:
            continue
        n = int(port.get('count') or 1)
        pool = next((pools[k] for k in kinds if len(pools.get(k, ())) >= n), None)
        if pool is None:
            return None
        out += pool[:n]
        del pool[:n]
    return out


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as handle:
        return handle.read()


def main():
    for name, kind in (('rj45', 'rj45'), ('rj45_console', 'cons'), ('sfp_cage', 'sfp'), ('qsfp_cage', 'qsfp'), ('sc_apc', 'pon')):
        record(fx, name, kind)
    record_cavity()
    ba.EXPORT_ONLY = set()  # draw everything, write nothing
    fx.export = lambda *a, **k: None
    src = read('frontend/src/lib/three/bootAssets.ts')
    slug = dict(re.findall(r"'([\w.-]+)'\s*:\s*'(chassis-[\w.-]+)'", src))
    fam = dict(re.findall(r"'(chassis-[\w.-]+)'\s*:\s*\{\s*body:\s*'([^']+\.glb)'", src))
    devices = {}
    for f in sorted(glob.glob(os.path.join(ROOT, 'network/devices/packs/*/manifest.json'))):
        for k, v in (json.loads(read(f)).get('assets') or {}).items():
            fam.setdefault(k, v['body'])
    for f in sorted(glob.glob(os.path.join(ROOT, 'network/devices/packs/*/devices/*.json'))):
        for d in json.loads(read(f))['devices']:
            c = slug.get(d['id'].split(':')[-1])
            if c in fam and d.get('ports'):
                devices.setdefault(os.path.basename(fam[c])[:-4], (c, d['ports']))
    drawn = {}
    for key, (build, rel) in fd.BUILDERS.items():
        stem = os.path.splitext(os.path.basename(rel))[0]
        if stem not in devices:
            continue
        SEEN.clear()
        try:
            build('unused')
        except Exception as err:  # noqa: BLE001 - textures are not needed: the sockets are drawn before the materials load
            if not SEEN:
                print('NOSOCKETS', key, str(err)[:80])
        drawn[stem] = list(SEEN)
    export = ba.export_visual_glb

    def split(filename, *a, **k):
        drawn.setdefault(os.path.splitext(os.path.basename(filename))[0], list(SEEN))
        SEEN.clear()
        return export(filename, *a, **k)
    ba.export_visual_glb = split
    SEEN.clear()
    ba.build_legacy_assets()
    rows, short = [], []
    for stem, (chassis, ports) in sorted(devices.items()):
        got = anchors(ports, drawn.get(stem, ()))
        if not got:
            short.append(stem)
            continue
        body = ', '.join('[' + ', '.join(f'{v:.4f}'.rstrip('0').rstrip('.') for v in s[1:] if v is not None) + ']' for s in got)
        rows.append(f"  '{chassis}': [{body}],")
    with open(os.path.join(ROOT, 'frontend/src/lib/three/autoAnchors.ts'), 'w', encoding='utf-8', newline='\n') as out:
        out.write('/** Generated by tools/blender/port_anchors.py. Port openings as each chassis model draws them, in pack port order:\n'
                  ' *  [x, y, w, h] on the front, plus the plane z for a rear port (metres, body frame). */\n'
                  'export const AUTO_PORT_ANCHORS: Record<string, readonly (readonly number[])[]> = {\n' + '\n'.join(rows) + '\n};\n')
    print('ANCHORS', len(rows), 'SHORT', len(short), ' '.join(short)[:900])


main()
