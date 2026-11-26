import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { buildScene, disposeScene, type DeviceDef } from './rack3d';
import {
  EIA_HOLE_OFFSETS_M, RAIL_BASE_M, U_M, eiaHoleYs, mountHoleYs, pduOutlets, pickManagerSlots, rackUnitYRange,
} from './rackHardware';

const dev = (id: string, u: number, h = 1): DeviceDef =>
  ({ id, u, h, kind: 'switch', brand: 'T', model: 'T', accent: 0x847e75, chassis: 0x1c1c1a, ports: 8, ptype: 'rj45' });

describe('EIA-310 rail pattern', () => {
  it('holes sit 15.875 / 15.875 / 12.7 mm apart across consecutive units', () => {
    const ys = [...eiaHoleYs(1), ...eiaHoleYs(2)].map((y) => y * 1000);
    const gaps = ys.slice(1).map((y, i) => +(y - ys[i]!).toFixed(3));
    expect(gaps).toEqual([15.875, 15.875, 12.7, 15.875, 15.875]);
    expect(EIA_HOLE_OFFSETS_M[2]! + 0.00635).toBeCloseTo(U_M, 5); // pattern is symmetric about the U centre
  });
  it('screws use the bottom hole of the lowest U and the top hole of the highest U', () => {
    const [lo, hi] = mountHoleYs(3, 2);
    expect(lo).toBeCloseTo(eiaHoleYs(3)[0]!, 6);
    expect(hi).toBeCloseTo(eiaHoleYs(4)[2]!, 6);
  });
});

describe('cable managers and PDU layout', () => {
  it('places managers only in free units, spaced, never at U1', () => {
    const devs = Array.from({ length: 10 }, (_, i) => ({ u: i + 2, h: 1 }));
    expect(pickManagerSlots(devs, 20, 8)).toEqual([12]); // U1 never; first free U after 10 busy
    expect(pickManagerSlots([...devs.slice(0, 9)], 20, 8)).toEqual([11]);
    const busy = new Set(devs.slice(0, 9).flatMap((d) => [d.u]));
    for (const u of pickManagerSlots(devs.slice(0, 9), 20, 8)) expect(busy.has(u)).toBe(false);
  });
  it('PDU has a C19 block under C13 rows and fits its length', () => {
    const o = pduOutlets(1.56);
    expect(o.filter((x) => x.kind === 'c19').length).toBeGreaterThan(0);
    expect(o.filter((x) => x.kind === 'c13').length).toBeGreaterThan(12);
    expect(o[0]!.kind).toBe('c19');
    expect(o.at(-1)!.y + o.at(-1)!.h / 2).toBeLessThan(1.56);
    for (let i = 1; i < o.length; i++) expect(o[i]!.y - o[i]!.h / 2).toBeGreaterThan(o[i - 1]!.y + o[i - 1]!.h / 2);
  });
});

describe('rack scene hardware', () => {
  const build = (sidePanels?: 'solid' | 'perforated') => buildScene({
    racks: [{ key: 'r', enclosure: 'apc', devices: [dev('a', 1), dev('b', 2), dev('c', 4, 2)], ruHeight: 42 }],
    links: [], sidePanels,
  });
  it('merges screws+nuts and PDU outlets; pdu has two bodies', () => {
    const b = build();
    try {
      const hw = b.root.getObjectByName('mount-hardware-merged') as THREE.Mesh;
      expect((hw.userData.partBoxes as unknown[]).length).toBe(3 * 4 * 2); // 3 devices x 4 holes x (screw+nut)
      expect((b.root.getObjectByName('pdu-vertical') as THREE.Mesh).userData.partBoxes).toHaveLength(2);
    } finally { disposeScene(b); }
  });
  it('perforated side panels carry an alpha-tested hole texture', () => {
    const b = build('perforated');
    try {
      const m = (b.root.getObjectByName('side-panels-merged') as THREE.Mesh).material as THREE.MeshStandardMaterial;
      expect(m.alphaTest).toBeGreaterThan(0);
      expect(m.map).toBeTruthy();
    } finally { disposeScene(b); }
  });
  it('places every device on its EIA U envelope without intersecting neighbours or rails', () => {
    const devices = [dev('a', 1), dev('b', 2), dev('c', 4, 2), dev('d', 7, 3)];
    const b = buildScene({ racks: [{ key: 'r', enclosure: 'apc', devices, ruHeight: 42 }], links: [] });
    try {
      const ranges: [number, number][] = [];
      for (const d of devices) {
        const [lo, hi] = rackUnitYRange(d.u, d.h);
        const group = b.root.getObjectByName(`device-${d.id}`)!;
        expect(group.position.y - (hi - lo) / 2).toBeCloseTo(lo, 6);
        expect(group.position.y + (hi - lo) / 2).toBeCloseTo(hi, 6);

        const chassis = new THREE.Box3().setFromObject(group.getObjectByName('chassis')!);
        expect(chassis.min.y).toBeGreaterThanOrEqual(lo);
        expect(chassis.max.y).toBeLessThanOrEqual(hi);
        expect(chassis.max.y - chassis.min.y).toBeCloseTo(d.h * U_M - 0.0015, 5);
        expect(chassis.max.x).toBeLessThan(0.4651 / 2 - 0.011); // clear of the EIA rail face
        ranges.push([chassis.min.y, chassis.max.y]);
      }
      for (let a = 0; a < ranges.length; a++) for (let c = a + 1; c < ranges.length; c++) {
        const [a0, a1] = ranges[a]!, [c0, c1] = ranges[c]!;
        expect(a0 >= c1 || c0 >= a1).toBe(true);
      }
      expect(RAIL_BASE_M + (1 - 1) * U_M).toBeCloseTo(rackUnitYRange(1, 1)[0], 12);
    } finally { disposeScene(b); }
  });
});
