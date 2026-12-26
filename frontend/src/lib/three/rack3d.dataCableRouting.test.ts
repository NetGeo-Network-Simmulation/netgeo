import { readFile } from 'node:fs/promises';
import { beforeAll, describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { glbFile } from './testGlbPath';
import { applyDoors, buildScene, disposeScene, type BuildOptions, type DeviceDef, type LinkDef } from './rack3d';
import { loadRackAssets } from './rackAssets';
import { loadBrandAssets } from './bootAssets';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

function dev(id: string, u: number, kind: DeviceDef['kind'], ports: number, ptype: DeviceDef['ptype']): DeviceDef {
  return {
    id, u, h: 1, kind, brand: 'Test', model: 'TST-1',
    accent: 0x847e75, chassis: 0x1c1c1a, ports, ptype,
  };
}

const link = (a: [string, number], b: [string, number], m = 'cat6a'): LinkDef =>
  ({ a, b, m, live: true });

function fixture(): BuildOptions {
  return {
    racks: [
      {
        key: 'A', enclosure: 'apc',
        devices: [
          dev('a-patch', 2, 'patch', 24, 'rj45'),
          dev('a-rj45', 3, 'switch', 24, 'rj45'),
          dev('a-fiber', 16, 'switch', 24, 'lc'),
          dev('a-top', 40, 'switch', 8, 'qsfp28'),
        ],
      },
      { key: 'B', enclosure: 'apc', devices: [dev('b-sw', 8, 'switch', 24, 'rj45')] },
    ],
    links: [
      link(['a-patch', 0], ['a-rj45', 0]),
      link(['a-rj45', 2], ['a-top', 0], 'om4'),
      link(['a-rj45', 4], ['b-sw', 4]),
      link(['a-top', 1], ['outside', 0], 'dac'),
    ],
  };
}

function deviceBoxes(built: ReturnType<typeof buildScene>, radius: number) {
  const owners = new Map<string, THREE.Box3>();
  built.root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh) || typeof obj.userData.dev !== 'string') return;
    if (!['chassis', 'front-plate', 'rear-plate', 'rack-ear'].includes(obj.name)) return;
    const box = new THREE.Box3().setFromObject(obj).expandByScalar(radius + 0.0005);
    const prior = owners.get(obj.userData.dev);
    if (prior) prior.union(box); else owners.set(obj.userData.dev, box);
  });
  return owners;
}

function faceViolations(built: ReturnType<typeof buildScene>, expectedCables: number): string[] {
      // face rectangle (front view), shrunk by 12 mm: a seam run sits <= 7 mm off the device edge plus the tube radius
      const faces = Object.entries(built.registry.devices).map(([id, d]) => {
        const c = d.group.getWorldPosition(new THREE.Vector3());
        return { id, cx: c.x, faceZ: d.faceZ, x: 0.2413 - 0.012, lo: c.y - d.def.h * 0.04445 / 2 + 0.012, hi: c.y + d.def.h * 0.04445 / 2 - 0.012 };
      });
      const cables = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
      expect(cables.length).toBe(expectedCables);
      // straight lead + the climb to the seam, measured along the cable from its own port; coax (50 mm bend) leads further forward
      const LEAD = (c: { mediaKey: string }) => (c.mediaKey === 'coax' ? 0.3 : 0.14);
      const violations: string[] = [];
      for (const cable of cables) {
        const pts = cable.routePoints!;
        const ends = cable.meta.ends ?? [];
        let along = 0;
        const total = cable.length;
        pts.forEach((pt, i) => {
          if (i) along += pt.distanceTo(pts[i - 1]!);
          for (const f of faces) {
            const inside = pt.z > f.faceZ && Math.abs(pt.x - f.cx) < f.x && pt.y > f.lo && pt.y < f.hi;
            if (!inside) continue;
            const own = ends.some((e) => e?.dev === f.id);
            const fromOwnPort = own && (along < LEAD(cable) || total - along < LEAD(cable));
            if (!fromOwnPort) violations.push(`${cable.meta.name} over ${f.id} at ${pt.toArray().map((v) => v.toFixed(3)).join(',')}`);
          }
        });
        // installed slack never sits inside any chassis
        for (const loop of cable.serviceLoops) {
          const lb = new THREE.Box3().setFromObject(loop);
          for (const [id, box] of deviceBoxes(built, 0)) if (lb.intersectsBox(box)) violations.push(`${loop.name} inside ${id}`);
        }
      }
      return violations;
}

describe('RC17 routed data-cable centerlines', () => {
  beforeAll(() => loadRackAssets(['apc'], nodeFetch));

  it('never enters a device envelope and keeps one full bend radius straight from each port', () => {
    const built = buildScene(fixture());
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try {
      const cables = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
      expect(cables).toHaveLength(4);
      for (const cable of cables) {
        expect(cable.routePoints?.length).toBeGreaterThan(32);
        const points = cable.routePoints!;
        const boxes = deviceBoxes(built, cable.radiusM);
        const start = points[0]!, end = points[points.length - 1]!;
        const violations: string[] = [];
        for (const point of points) {
          if (point.distanceTo(start) < 0.012 || point.distanceTo(end) < 0.012) continue;
          for (const [id, box] of boxes) {
            if (box.containsPoint(point)) {
              violations.push(`${cable.meta.name} inside ${id} at ${point.toArray().map((v) => v.toFixed(4)).join(',')} box ${box.min.toArray().map((v) => v.toFixed(4)).join(',')}..${box.max.toArray().map((v) => v.toFixed(4)).join(',')}`);
            }
          }
        }
        expect(violations).toEqual([]);

        // A closed front door caps the lane depth (RC18 F-02): a stiff cable may keep less than the 4 mm straight lead
        const straight = Math.min(cable.minBendM! * 0.5, 0.004);
        const atStart = cable.curve.getPointAt(Math.min(1, straight / cable.length));
        const atEnd = cable.curve.getPointAt(Math.max(0, 1 - straight / cable.length));
        const portProbes: [THREE.Vector3, THREE.Vector3][] = [[atStart, start]];
        if (cable.meta.devs.length === 2) portProbes.push([atEnd, end]);
        for (const [probe, port] of portProbes) {
          expect(Math.abs(probe.x - port.x), cable.meta.name).toBeLessThan(1e-4);
          expect(Math.abs(probe.y - port.y), cable.meta.name).toBeLessThan(1e-4);
        }
      }
    } finally {
      disposeScene(built);
    }
  });

  // These four look at the planned line (gravity off): without a cable manager beside the unit the real cables hang lower, see 'cables under their own weight'.
  it('never runs a cable across a faceplate: only the lead from its own port is over a face, loops stay out of chassis (RC19 R19-01)', () => {
    const opts = fixture();
    opts.links.push({ ...link(['a-rj45', 10], ['b-sw', 10], 'dac'), cable: { profileKey: 'fs-q28-pc05', stockLengthM: 15 } });
    const built = buildScene({ ...opts, gravity: false });
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try {
      const violations = faceViolations(built, 5);
      expect(violations).toEqual([]);
    } finally { disposeScene(built); }
  });

  it('1U neighbours (UDM-Pro style, ports mid-face): data cables still never run across a face (RC20 R19-01)', () => {
    const udm = (id: string, u: number) => dev(id, u, 'switch', 10, 'rj45');
    const built = buildScene({ gravity: false,
      racks: [{ key: 'A', enclosure: 'apc', devices: [udm('u1', 10), udm('u2', 11), dev('u3', 20, 'switch', 24, 'rj45'), udm('u4', 12)] }],
      links: [0, 1, 2, 3, 4, 5, 6, 7].map((i) => link(['u2', i], i % 2 ? ['u3', i] : ['u4', i], ['cat6a', 'dac', 'om4'][i % 3])).concat(link(['u2', 8], ['outside', 0]), link(['u2', 9], ['u1', 9])),
    });
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try { expect(faceViolations(built, 10)).toEqual([]); } finally { disposeScene(built); }
  });

  it('coax (50 mm bend) between adjacent 1U devices rises to the seam in the y-z plane, never across a face (RC22 R19-01)', () => {
    const udm = (id: string, u: number) => dev(id, u, 'switch', 10, 'rj45');
    const built = buildScene({ gravity: false,
      racks: [{ key: 'A', enclosure: 'apc', devices: [udm('c1', 10), udm('c2', 11), udm('c3', 12)] }],
      links: [link(['c1', 0], ['c2', 1], 'coax'), link(['c2', 4], ['c3', 5], 'coax'), link(['c1', 7], ['c3', 8], 'coax')],
    });
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try { expect(faceViolations(built, 3)).toEqual([]); } finally { disposeScene(built); }
  });

  it('real UDM-Pro (1U, ports at face mid-height) next to other devices: no segment over its face but the own-port lead (RC21 R19-01: cat6a/dac/om4 seam runs, never the legacy port-height run)', async () => {
    await loadBrandAssets(['chassis-ubiquiti-udm-pro'], nodeFetch, new Set());
    const udm: DeviceDef = {
      ...dev('udm', 10, 'switch', 11, 'rj45'), model: 'UDM-Pro', brand: 'Ubiquiti', chassisAsset: 'chassis-ubiquiti-udm-pro',
      bodyWidthM: 0.442, bodyDepthM: 0.2,
    };
    const built = buildScene({ gravity: false,
      racks: [{ key: 'A', enclosure: 'apc', devices: [dev('below', 9, 'switch', 24, 'rj45'), udm, dev('above', 11, 'switch', 24, 'rj45'), dev('far', 20, 'switch', 24, 'rj45')] }],
      links: [link(['udm', 0], ['above', 3]), link(['udm', 3], ['below', 5], 'dac'), link(['udm', 6], ['far', 7], 'om4'), link(['udm', 9], ['above', 9], 'dac'), link(['udm', 10], ['far', 2], 'om4'), link(['udm', 8], ['below', 12], 'cat6a')],
    });
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try {
      expect(faceViolations(built, 6)).toEqual([]);
    } finally { disposeScene(built); }
  });

  // RC23 F-08 supersedes the RC18 F-02 "behind the closed door" plane: a plug's rigid length (30-55 mm) plus a >= 4xOD
  // (10xOD fibre) S-bend into the channel needs 85-115 mm in front of the faceplate; the closed door sits 57 mm ahead.
  // Every data run may therefore stand out past the closed door by at most 0.1 m (the RC22 coax rule, now for all media).
  it('keeps every data cable within 0.1 m of the closed front door plane (RC18 F-02 / RC23 F-08)', () => {
    const opts = fixture();
    opts.links.push(link(['a-rj45', 6], ['a-patch', 6], 'coax'), link(['a-rj45', 8], ['outside', 0], 'coax'));
    const built = buildScene(opts);
    applyDoors(built.registry, true);
    built.root.updateMatrixWorld(true);
    try {
      const door = built.root.getObjectByName('door_front');
      expect(door).toBeTruthy();
      const doorBox = new THREE.Box3().setFromObject(door!);
      const cables = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
      expect(cables.some((c) => c.minBendM! > 0.03)).toBe(true);
      for (const cable of cables) {
        const frontMost = Math.max(...cable.routePoints!.map((p) => p.z)) + cable.radiusM;
        expect(frontMost, cable.meta.name).toBeLessThan(doorBox.min.z + 0.1 + (cable.faceplateClearanceM ?? 0)); // + a QSFP DAC's datasheet straight lead
      }
    } finally { disposeScene(built); }
  });

  it('crosses the rack roof only along the authored rear-corner grommet and rises vertically', async () => {
    await loadRackAssets(['apc'], nodeFetch);
    const built = buildScene(fixture());
    try {
      const rack = built.registry.racks.A!;
      const cable = built.registry.cables.find((c) => c.mediaKey === 'dac')!;
      // the bundle leaves through the grommet on its own side of the rack
      const top = cable.curve.getSpacedPoints(400).find((p) => p.y > rack.h)!;
      const entry = ['roof_entry_0', 'roof_entry_1'].map((name) => rack.group.getObjectByName(name)!)
        .sort((p, q) => Math.abs(p.getWorldPosition(new THREE.Vector3()).x - top.x) - Math.abs(q.getWorldPosition(new THREE.Vector3()).x - top.x))[0]!;
      expect(entry).toBeDefined();
      const centre = entry.getWorldPosition(new THREE.Vector3());
      expect(centre.z).toBeLessThan(0);
      const halfW = Number(entry.userData.w_mm) / 2000;
      const halfD = Number(entry.userData.d_mm) / 2000;
      const roofY = rack.h;
      let below = cable.curve.getPointAt(0);
      let above = cable.curve.getPointAt(1);
      for (let i = 0; i <= 1000; i++) {
        const p = cable.curve.getPointAt(i / 1000);
        if (p.y <= roofY - 0.005) below = p;
        if (p.y >= roofY + 0.005) {
          above = p;
          break;
        }
      }
      for (const p of [below, above]) {
        expect(Math.abs(p.x - centre.x)).toBeLessThan(halfW);
        expect(Math.abs(p.z - centre.z)).toBeLessThan(halfD);
      }
      expect(Math.abs(above.x - below.x)).toBeLessThan(3e-3);
      expect(Math.abs(above.z - below.z)).toBeLessThan(3e-3);
      const roofHits: THREE.Intersection[] = [];
      new THREE.Raycaster(
        new THREE.Vector3(centre.x, rack.h + 0.2, centre.z),
        new THREE.Vector3(0, -1, 0),
      ).intersectObject(rack.group, true).forEach((hit) => {
        if (hit.point.y > rack.h - 0.025) roofHits.push(hit);
      });
      expect(roofHits).toEqual([]);
    } finally {
      disposeScene(built);
    }
  });
});

describe('dressed bundles', () => {
  it('data cables share one tight bundle on the side most ports are on, power leads take the other side, straps hold both', () => {
    const built = buildScene({
      racks: [{ key: 'A', enclosure: 'apc', powerDomain: 'dc', devices: [
        dev('top', 38, 'switch', 24, 'rj45'), dev('low', 14, 'switch', 24, 'rj45'),
        { ...dev('rect', 30, 'rectifier', 0, 'rj45'), h: 2, chassisAsset: 'chassis-delta-dps-2900b-48-3', powerInlets: [] },
        ...[24, 20].map((u) => ({ ...dev('sw' + u, u, 'switch', 0, 'rj45'), powerInlets: ['A', 'B'].map((side, i) => ({ slotId: 'psu' + (i + 1), domain: 'dc' as const, inletType: 'dc-ring-lug' as const, side: side as 'A' | 'B' })) })),
      ] }],
      links: Array.from({ length: 10 }, (_, i) => link(['top', i], ['low', i])),
    });
    try {
      const rack = built.registry.racks.A!, y = 1.2, front = rack.d / 2 - 0.23; // the vertical manager beside the rail
      const at = (power: boolean) => built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr') === power).flatMap((c) => {
        const pts = c.curve.getSpacedPoints(400), k = pts.findIndex((p, i) => pts[i + 1] && (p.y - y) * (pts[i + 1]!.y - y) <= 0 && p.z > front && Math.abs(p.x - rack.x) > 0.23);
        return k < 0 ? [] : [pts[k]!];
      });
      const data = at(false), power = at(true);
      expect(data).toHaveLength(10);
      expect(new Set(data.map((p) => Math.sign(p.x - rack.x))).size).toBe(1);
      for (const p of power) expect(Math.sign(p.x - rack.x)).toBe(-Math.sign(data[0]!.x - rack.x));
      const spread = new THREE.Box3().setFromPoints(data).getSize(new THREE.Vector3());
      expect(Math.max(spread.x, spread.z)).toBeLessThan(0.035); // ten 6 mm cords lie together...
      for (let i = 0; i < data.length; i++) for (let j = 0; j < i; j++) expect(data[i]!.distanceTo(data[j]!)).toBeGreaterThan(0.0052); // ...without sharing space
      expect((built.root.getObjectByName('cable-straps-instanced') as THREE.InstancedMesh).count).toBeGreaterThan(3);
    } finally { disposeScene(built); }
  });
});

describe('the way from the tray to a port', () => {
  it('goes down the vertical manager, along inside the horizontal one next to the unit, and out between its fingers', () => {
    const racks = [{ key: 'A', enclosure: 'apc', devices: [dev('m1', 27, 'duct', 0, 'rj45'), dev('sw', 26, 'switch', 48, 'rj45'), dev('m2', 24, 'duct', 0, 'rj45')] }, { key: 'B', enclosure: 'apc', devices: [dev('far', 20, 'switch', 48, 'rj45')] }];
    const built = buildScene({ gravity: false, racks, links: Array.from({ length: 14 }, (_, k): LinkDef => ({ a: ['sw', k * 2 + (k % 2)], b: ['far', k], m: 'cat6a', live: false })) });
    try {
      const rack = built.registry.racks.A!, units = ['m1', 'm2'].map((id) => built.registry.devices[id]!.group.position.y), face = built.registry.devices.sw!.faceZ;
      for (const c of built.registry.cables.filter((q) => q.routePoints)) {
        const pts = c.curve.getSpacedPoints(600).filter((p) => Math.abs(p.x - rack.x) < rack.w / 2 && p.z > face);
        const sideways = pts.filter((p, i) => i > 0 && Math.abs(p.x - rack.x) < 0.2 && Math.abs(p.x - pts[i - 1]!.x) > 3 * Math.abs(p.y - pts[i - 1]!.y));
        for (const p of sideways) {
          expect(Math.min(...units.map((y) => Math.abs(p.y - y))), c.meta.name).toBeLessThan(0.0245); // inside the unit the manager takes
          expect(p.z - face, c.meta.name).toBeLessThan(0.076); // behind the tips of its fingers
        }
        const down = pts.filter((p) => Math.abs(p.x - rack.x) > 0.25 && p.y > units[0]! + 0.12 && p.y < rack.h - 0.25 && p.z > rack.d / 2 - 0.25);
        for (const p of down) expect(Math.abs(p.z - (rack.d / 2 - 0.139)), c.meta.name).toBeLessThan(0.075); // in the manager between rail and side panel
      }
    } finally { disposeScene(built); }
  });
});

describe('cables under their own weight', () => {
  const lowest = (managers: boolean, gravity: boolean) => {
    const devices = [...(managers ? [dev('m1', 27, 'duct', 0, 'rj45')] : []), dev('sw', 26, 'switch', 48, 'rj45')];
    const built = buildScene({ gravity, racks: [{ key: 'A', enclosure: 'apc', devices }, { key: 'B', enclosure: 'apc', devices: [dev('far', 20, 'switch', 48, 'rj45')] }], links: [10, 14, 18, 22].map((k): LinkDef => ({ a: ['sw', k], b: ['far', k], m: 'cat6a', live: false })) });
    const rack = built.registry.racks.A!, y = built.registry.devices.sw!.group.position.y, port = 0.0095;
    const at = built.registry.cables.filter((c) => c.routePoints).map((c) => ({
      low: Math.min(...c.curve.getSpacedPoints(400).filter((p, k) => (k * c.length) / 400 > 0.06 && p.z > 0 && Math.abs(p.x - rack.x) < 0.2).map((p) => p.y - y)) - port, bend: c.minBendM!,
      tight: Math.min(...[...Array(120).keys()].slice(4).map((k) => { const [a, b, d] = [k - 3, k, k + 3].map((q) => c.curve.getPointAt((q * 0.004) / c.length)) as [THREE.Vector3, THREE.Vector3, THREE.Vector3]; const area = b.clone().sub(a).cross(d.clone().sub(a)).length() / 2; return area < 1e-9 ? 9 : (a.distanceTo(b) * b.distanceTo(d) * a.distanceTo(d)) / (4 * area); })),
    }));
    disposeScene(built);
    return at;
  };
  it('rest in the horizontal manager, and sag below their ports where there is none', () => {
    const held = lowest(true, true), hanging = lowest(false, true), drawn = lowest(false, false);
    for (const c of held) expect(c.low).toBeGreaterThan(-0.004); // nothing falls back over the unit
    for (const [k, c] of drawn.entries()) expect(c.low).toBeGreaterThan(hanging[k]!.low);
    expect(Math.max(...drawn.map((c, k) => c.low - hanging[k]!.low))).toBeGreaterThan(0.012);
    for (const c of [...held, ...hanging]) expect(c.tight).toBeGreaterThan(c.bend * 0.75); // no kink where it leaves the plug or the tie
  });
});

describe('cables without straps', () => {
  it('keep their plugs and length, fall in front of the units and stay above the floor', () => {
    const racks = [{ key: 'A', enclosure: 'apc', devices: [dev('top', 38, 'switch', 24, 'rj45'), dev('low', 20, 'switch', 24, 'rj45')] }];
    const links = [0, 1, 2].map((k): LinkDef => ({ a: ['top', k], b: ['low', k + 4], m: 'cat6a', live: false }));
    const tied = buildScene({ racks, links }), loose = buildScene({ racks, links: links.map((l) => ({ ...l, cable: { dressing: 'loose' as const } })) });
    try {
      loose.registry.cables.forEach((c, k) => {
        if (!c.routePoints) return; // power cords are not patched ports
        const was = tied.registry.cables[k]!, pts = c.routePoints!;
        expect(pts[0]!.distanceTo(was.routePoints![0]!)).toBeLessThan(0.002);
        expect(pts.at(-1)!.distanceTo(was.routePoints!.at(-1)!)).toBeLessThan(0.002);
        expect((c.length + (c.coil?.usedM ?? 0)) / c.stockLengthM!).toBeCloseTo(1, 1); // every metre bought is there
        expect(Math.abs(c.routeM! - was.length)).toBeLessThan(0.1); // a strapped one may take the way round by the post to use up its length
        expect(Math.min(...pts.map((p) => p.y))).toBeGreaterThan(0);
        for (const d of Object.values(loose.registry.devices)) {
          const y = d.group.position.y, h = (d.def.h * 0.04445) / 2;
          expect(pts.some((p) => Math.abs(p.y - y) < h && Math.abs(p.x - loose.registry.racks.A!.x) < 0.22 && p.z < d.faceZ - 0.004)).toBe(false);
        }
      });
      const ties = loose.root.getObjectByName('cable-straps-instanced') as THREE.InstancedMesh | undefined, at = new THREE.Matrix4();
      for (let k = 0; k < (ties?.count ?? 0); k++) { // only the spare of power cords, behind the units, is still tied
        ties!.getMatrixAt(k, at);
        expect(at.elements[14]).toBeLessThan(0);
      }
    } finally { disposeScene(tied); disposeScene(loose); }
  });
});

describe('spare cable and chosen sides', () => {
  const racks = [{ key: 'A', enclosure: 'apc', devices: [dev('top', 38, 'switch', 24, 'rj45'), dev('low', 26, 'switch', 24, 'rj45')] }];
  const link = (k: number, cable: LinkDef['cable']): LinkDef => ({ a: ['top', k], b: ['low', k], m: 'cat6a', live: false, cable });
  it('coils what the route does not use beside the post, without two coils in one place', () => {
    const built = buildScene({ racks, links: [0, 1, 2].map((k) => link(k, { stockLengthM: 3 })) });
    try {
      const data = built.registry.cables.filter((c) => c.coil);
      expect(data).toHaveLength(3);
      for (const c of data) {
        expect(c.coil!.usedM + c.length).toBeGreaterThan(2.6);
        expect(c.coil!.usedM + c.length).toBeLessThanOrEqual(3);
      }
    } finally { disposeScene(built); }
  });
  it('folds the short spare of a panel-to-switch cord into the manager between them, behind the door', () => {
    const stack = [{ key: 'A', enclosure: 'apc', devices: [dev('pp', 40, 'patch', 24, 'rj45'), dev('duct', 39, 'duct', 0, 'rj45'), dev('sw', 38, 'switch', 24, 'rj45')] }];
    const built = buildScene({ racks: stack, links: [0, 5, 9].map((k): LinkDef => ({ a: ['pp', k], b: ['sw', k], m: 'cat6a', live: false, cable: { stockLengthM: 0.5 } })) });
    try {
      const rack = built.registry.racks.A!, data = built.registry.cables.filter((c) => c.routePoints);
      for (const c of data) {
        expect(c.coil).toBeUndefined();
        expect(c.length).toBeGreaterThan(0.33);
        expect(c.length).toBeLessThanOrEqual(0.5);
        expect(Math.max(...c.routePoints!.map((p) => p.z))).toBeLessThan(rack.d / 2 + 0.1);
      }
    } finally { disposeScene(built); }
  });
  it('straps a cable to the post the user picked', () => {
    const built = buildScene({ racks, links: [link(3, { dressing: 'left' }), link(4, { dressing: 'right' })] });
    try {
      const x = built.registry.racks.A!.x;
      const [l, r] = built.registry.cables.filter((c) => c.routePoints).map((c) => c.routePoints!.reduce((m, p) => (Math.abs(p.x - x) > Math.abs(m) ? p.x - x : m), 0));
      expect(l).toBeLessThan(-0.2);
      expect(r).toBeGreaterThan(0.2);
    } finally { disposeScene(built); }
  });
});
