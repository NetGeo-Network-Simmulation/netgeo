import { readFile } from 'node:fs/promises';
import { deepestOverlap } from './cableContact';
import { beforeAll, describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { glbFile } from './testGlbPath';
import { applyDoors, buildScene, disposeScene, type BuiltScene, type DeviceDef, type LinkDef } from './rack3d';
import { loadRackAssets } from './rackAssets';
import { loadBrandAssets } from './bootAssets';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

const dev = (id: string, u: number, groups: DeviceDef['portGroups'], extra: Partial<DeviceDef> = {}): DeviceDef => ({
  id, u, h: 1, kind: 'switch', brand: 'Test', model: 'TST', accent: 0x847e75, chassis: 0x1c1c1a,
  ports: groups!.reduce((n, g) => n + g.count, 0), ptype: groups![0]!.type, portGroups: groups, ...extra,
});
const L = (a: [string, number], b: [string, number], m = 'cat6a'): LinkDef => ({ a, b, m, live: false });

/** Every front-view port opening a data cable covers. A cable may only sit over its own two ports; anything else (other
 *  ports of its own device included) is a violation. Capsule test: centerline within the tube radius of the opening. */
function portOcclusions(built: BuiltScene): string[] {
  const rects: { dev: string; port: number; x0: number; x1: number; y0: number; y1: number; z: number }[] = [];
  for (const [id, d] of Object.entries(built.registry.devices)) {
    for (const [k, ref] of Object.entries(d.portRefs)) {
      const c = d.group.localToWorld(ref.clone()), s = d.portSizes[Number(k)]!;
      rects.push({ dev: id, port: Number(k), x0: c.x - s.x / 2, x1: c.x + s.x / 2, y0: c.y - s.y / 2, y1: c.y + s.y / 2, z: c.z });
    }
  }
  const out: string[] = [];
  for (const cable of built.registry.cables) {
    if (cable.mediaKey.startsWith('pwr')) continue;
    const own = new Set((cable.meta.ends ?? []).flatMap((e) => (e ? [`${e.dev}:${e.port}`] : [])));
    const pts = cable.curve.getSpacedPoints(Math.ceil(cable.length / 0.002));
    const hits = new Set<string>();
    for (const p of pts) {
      for (const r of rects) {
        if (p.z <= r.z || own.has(`${r.dev}:${r.port}`)) continue;
        const dx = Math.max(r.x0 - p.x, 0, p.x - r.x1), dy = Math.max(r.y0 - p.y, 0, p.y - r.y1);
        if (Math.hypot(dx, dy) < cable.radiusM) hits.add(`${r.dev}:${r.port + 1}`);
      }
    }
    if (hits.size) out.push(`${cable.meta.name} covers ${[...hits].join(' ')}`);
  }
  return out;
}

/** No horizontal (x) run longer than one bend radius at a height between a device's top and bottom port rows. */
function portHeightRuns(built: BuiltScene): string[] {
  const out: string[] = [];
  const bands = Object.entries(built.registry.devices).flatMap(([id, d]) => {
    const ys = Object.entries(d.portRefs).map(([k, r]) => {
      const c = d.group.localToWorld(r.clone()); return [c.y - d.portSizes[Number(k)]!.y / 2, c.y + d.portSizes[Number(k)]!.y / 2];
    });
    const xs = Object.values(d.portRefs).map((q) => d.group.localToWorld(q.clone()).x); // beside the outermost port there is nothing to cover
    return ys.length ? [{ id, x0: Math.min(...xs), x1: Math.max(...xs), lo: Math.min(...ys.map((v) => v[0]!)), hi: Math.max(...ys.map((v) => v[1]!)), faceZ: d.group.localToWorld(Object.values(d.portRefs)[0]!.clone()).z }] : [];
  });
  for (const cable of built.registry.cables) {
    if (cable.mediaKey.startsWith('pwr')) continue;
    const pts = cable.curve.getSpacedPoints(Math.ceil(cable.length / 0.002));
    for (const b of bands) {
      let run = 0;
      for (let i = 1; i < pts.length; i++) {
        const p = pts[i]!, q = pts[i - 1]!;
        const inBand = p.y > b.lo && p.y < b.hi && p.z > b.faceZ && p.x > b.x0 && p.x < b.x1 && Math.abs(p.y - q.y) < Math.abs(p.x - q.x);
        run = inBand ? run + Math.abs(p.x - q.x) : 0;
        if (run > 0.03) { out.push(`${cable.meta.name} runs sideways at port height of ${b.id}`); break; }
      }
    }
  }
  return out;
}

describe('RC23 F-08 strict cable routing: sideways only in a channel, never over another port', () => {
  beforeAll(async () => {
    await loadRackAssets(['apc'], nodeFetch);
    await loadBrandAssets(['chassis-mikrotik-hex-rb750gr3'], nodeFetch, new Set());
  });

  it('founder rack (48-port switch, generic EOS/FRR, CCR, C8235, MX204, hEX) keeps every port uncovered', () => {
    const mixed = [{ type: 'rj45' as const, count: 8 }, { type: 'sfp28' as const, count: 4 }, { type: 'qsfp28' as const, count: 2 }];
    const built = buildScene({ gravity: false, // the planned line; without managers the real cables hang lower
      racks: [{ key: 'A', enclosure: 'apc', devices: [
        dev('sw', 20, [{ type: 'rj45', count: 48 }, { type: 'sfp28', count: 8 }]),
        dev('eos', 19, mixed),
        dev('frr', 16, mixed, { kind: 'fw' }),
        dev('ccr', 15, [{ type: 'rj45', count: 1 }, { type: 'sfp28', count: 14 }]),
        dev('c8235', 14, [{ type: 'rj45', count: 2 }, { type: 'sfp28', count: 2 }]),
        dev('mx204', 13, [{ type: 'qsfp28', count: 4 }, { type: 'sfp28', count: 8 }]),
        dev('hex', 11, [{ type: 'rj45', count: 5 }], {
          chassisAsset: 'chassis-mikrotik-hex-rb750gr3', rackMounted: false, bodyWidthM: 0.113, bodyDepthM: 0.089,
        }),
      ] }],
      links: [
        L(['sw', 0], ['hex', 0]), L(['sw', 1], ['c8235', 1]), L(['sw', 2], ['frr', 0]), L(['sw', 4], ['eos', 0]),
        L(['sw', 6], ['c8235', 0]), L(['sw', 30], ['hex', 2]), L(['sw', 47], ['eos', 7]), L(['sw', 13], ['sw', 40]),
        L(['sw', 49], ['ccr', 6], 'os2'), L(['ccr', 3], ['mx204', 4], 'om3'), L(['mx204', 0], ['eos', 13], 'dac'),
        L(['eos', 12], ['frr', 12], 'dac'), L(['eos', 8], ['frr', 9], 'om4'), L(['frr', 3], ['ccr', 0]),
        L(['mx204', 11], ['outside', 0], 'os2'), L(['hex', 4], ['c8235', 3], 'coax'),
      ],
    });
    applyDoors(built.registry, false);
    built.root.updateMatrixWorld(true);
    try {
      expect(built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'))).toHaveLength(16);
      expect(portOcclusions(built)).toEqual([]);
      expect(portHeightRuns(built)).toEqual([]);
    } finally { disposeScene(built); }
  }, 30_000); // over the 5 s default when the whole suite loads the machine

  it('a dense 48-port patch between stacked switches with no free U stacks its cables in front of the seam, none through another', () => {
    const sw = (id: string, u: number) => dev(id, u, [{ type: 'rj45', count: 48 }, { type: 'sfp28', count: 4 }]);
    const links: LinkDef[] = [];
    for (let i = 0; i < 24; i++) links.push(L(['s1', i], ['s2', 47 - i]));
    for (let i = 0; i < 4; i++) links.push(L(['s1', 48 + i], ['s3', 48 + i], i % 2 ? 'dac' : 'om4'));
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [sw('s1', 10), sw('s2', 11), sw('s3', 12)] }], links });
    built.root.updateMatrixWorld(true);
    try {
      // 24 solid cables do not fit in a seam without height: some must hang in front of ports, but they share no space and stay put
      const data = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
      expect(deepestOverlap(data.map((c) => ({ curve: c.curve, radiusM: c.radiusM }))).depth).toBeLessThan(0.003); // half a cable at worst, in a gap that holds none
      const front = Math.max(...data.flatMap((c) => c.routePoints!.map((p) => p.z)));
      expect(front - built.registry.racks.A!.d / 2).toBeLessThan(0.16);
    } finally { disposeScene(built); }
  });
});

describe('RC22 F-10 desk units', () => {
  it('a desk/wall unit stands on a 1U rail shelf instead of floating in the bay', () => {
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [dev('hex', 11, [{ type: 'rj45', count: 5 }], {
      rackMounted: false, bodyWidthM: 0.113, bodyDepthM: 0.089,
    })] }], links: [] });
    built.root.updateMatrixWorld(true);
    try {
      const g = built.registry.devices.hex!.group;
      const shelf = g.getObjectByName('desk-shelf')!;
      expect(shelf).toBeTruthy();
      const sb = new THREE.Box3().setFromObject(shelf);
      expect(sb.max.x - sb.min.x).toBeGreaterThan(0.465); // ears reach both 19-inch mounting-hole lines
      const body = new THREE.Box3().setFromObject(g.getObjectByName('chassis')!); // procedural envelope (no GLB in node)
      expect(Math.abs(body.min.y - (sb.min.y + 0.002))).toBeLessThan(0.001); // resting on the 2 mm plate
    } finally { disposeScene(built); }
  });
});
