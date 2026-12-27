import { describe, expect, it } from 'vitest';
import { DC_DROP_V, dcCable, dcDrop, dcFeeders } from './dcFeeders';
import { buildScene, disposeScene, type DeviceDef, type RackBay } from './rack3d';
import type { SiteRoom } from './roomPlan';

const dev = (id: string, u: number, h: number, kind: DeviceDef['kind'], more: Partial<DeviceDef> = {}): DeviceDef => ({ id, u, h, kind, brand: 'T', model: id, accent: 0, chassis: 0x202020, ports: 0, ...more }) as DeviceDef;
const load = (id: string, u: number) => dev(id, u, 1, 'switch', { powerInlets: (['A', 'B'] as const).map((side, i) => ({ slotId: `psu${i + 1}`, domain: 'dc' as const, inletType: 'dc-ring-lug' as const, side, inferred: true })) });
const rect = (id: string) => dev(id, 20, 5, 'rectifier', { chassisAsset: 'chassis-vertiv-netsure-7100-17k5', bodyDepthM: 0.442 });
const bay = (key: string, devices: DeviceDef[], more: Partial<RackBay> = {}): RackBay => ({ key, name: key, enclosure: 'apc', powerDomain: 'dc', devices, dcLoadW: 600, ...more });
const both = () => ['B', 'A'] as const;
const room: SiteRoom = { width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items: [] };

describe('-48 V feeders between racks', () => {
  it('sizes the pair by its protection and by a drop of at most 1 V', () => {
    expect(dcCable(600, 5).size).toBe('2x1x6');
    const far = dcCable(1500, 20);
    expect(far.size).toBe('2x1x35');
    expect(dcDrop(far, 20)).toBeLessThanOrEqual(DC_DROP_V);
    expect(dcCable(null, 4)).toMatchObject({ size: '2x1x35', protectA: 160 }); // nothing published: as much as the unit takes in
  });

  it('takes A and B from different rectifiers when there are two, and from the DC panel when there is none', () => {
    const load = bay('L', []), one = bay('P', [rect('r1')]), two = bay('Q', [rect('r2')]);
    const from = (racks: RackBay[]) => dcFeeders(racks, both, 10).map((f) => `${f.to}${f.side}<${f.dev ?? 'panel'}`);
    expect(from([load, one])).toEqual(['LB<r1', 'LA<r1']);
    expect(from([load, one, two])).toEqual(['LB<r2', 'LA<r1']);
    expect(from([load])).toEqual(['LB<panel', 'LA<panel']);
    expect(from([bay('M', [], { powerDomain: 'ac' }), one])).toEqual([]);
  });

  it('gives A and B a unit each and joins both ends of every cable below the floor', () => {
    const rows = [{ id: 'a', z: -1.2, turn: 0 as const }, { id: 'b', z: 1.2, turn: 180 as const }];
    for (const [at, second] of [[room, undefined], [{ ...room, depth_m: 8.4, rows }, 'b']] as const) {
      const built = buildScene({ racks: [bay('P', [rect('r1')]), bay('L', [load('sw', 10)], { row: second })], links: [], floor: true, room: at });
      built.root.updateMatrixWorld(true);
      let units = 0;
      built.root.traverse((o) => { if (o.name === 'dc-distribution-unit') units++; });
      expect(units).toBe(2);
      expect(built.registry.floorEnds.size).toBe(8); // two feeders, two conductors, two ends
      const legs = built.registry.cables.filter((c) => c.meta.name.startsWith('feeder-'));
      expect(legs).toHaveLength(8);
      for (const c of legs) expect(c.curve.getPointAt(1).y, c.meta.name).toBeCloseTo(0, 2);
      expect(built.hall.getObjectByName('floor-dc-neg')).toBeTruthy();
      expect(built.hall.getObjectByName('floor-dc-rtn')).toBeTruthy();
      disposeScene(built);
    }
  });
});

it('dresses the -48 V leads like the rest of the rack: at the side, tied, and never bent tighter than their datasheet allows', () => {
  const built = buildScene({ racks: [bay('P', [rect('r1')]), bay('L', [load('s1', 10), load('s2', 14), load('s3', 20)])], links: [], floor: true, room });
  const leads = built.registry.cables.filter((c) => /^pwrDC/.test(c.mediaKey));
  expect(leads).toHaveLength(12 + 8);
  const tight: string[] = [];
  for (const c of leads) {
    const n = Math.ceil(c.length / 0.01), p = c.curve.getSpacedPoints(n), feeder = c.meta.name.startsWith('feeder-'), least = feeder ? c.radiusM * 8 : 0.038;
    let bend = Infinity;
    for (let i = 3; i < n - 2; i++) {
      const [a, b, q] = [p[i - 1]!, p[i]!, p[i + 1]!], area = b.clone().sub(a).cross(q.clone().sub(a)).length();
      if (area > 1e-9) bend = Math.min(bend, (a.distanceTo(b) * b.distanceTo(q) * q.distanceTo(a)) / (2 * area));
    }
    if (bend < least * 0.8) tight.push(`${c.meta.name} ${(bend * 1000).toFixed(0)} of ${(least * 1000).toFixed(0)} mm`);
    // upright stretches stand at a side of the rack; in the middle of it only the few centimetres below a terminal
    let free = 0;
    const rack = built.registry.racks[c.meta.name.includes('-from-') ? 'P' : 'L']!;
    for (let i = 5; i < n - 5; i++) if (Math.abs(p[i + 1]!.y - p[i - 1]!.y) > 0.0199 && Math.abs(p[i]!.x - rack.x) < 0.13) free++;
    expect(free, c.meta.name).toBeLessThan(15);
  }
  expect(tight).toEqual([]);
  const bands = built.root.getObjectByName('cable-straps-instanced') as { count: number } | undefined;
  expect(bands!.count).toBeGreaterThanOrEqual(10);
  disposeScene(built);
});
