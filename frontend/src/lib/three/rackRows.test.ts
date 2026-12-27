import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { applyUnderfloor, buildScene, devicePortWorld, disposeScene, type DeviceDef, type LinkDef, type RackBay } from './rack3d';
import { defaultRoom, itemProblem, rowProblem, wideEnough, withRow, type RowSize, type SiteRoom } from './roomPlan';

const sw = (id: string, u: number): DeviceDef => ({ id, u, h: 1, kind: 'switch', brand: 'x', model: id, ports: 24, ptype: 'rj45' } as unknown as DeviceDef);
const rack = (key: string, row: string): RackBay => ({ key, enclosure: 'apc', row, devices: [sw(`${key}-1`, 10), sw(`${key}-2`, 20)] });
const room: SiteRoom = { ...defaultRoom({ w: 1.3, d: 1 }), width_m: 6, depth_m: 8.4, rows: [{ id: 'a', z: -1.2, turn: 0 }, { id: 'b', z: 1.2, turn: 180 }] };
const L = (a: string, pa: number, b: string, pb: number, more: Partial<LinkDef> = {}): LinkDef => ({ a: [a, pa], b: [b, pb], m: 'cat6a', live: true, ...more });
const links = [L('r1-1', 0, 'r1-2', 0), L('r1-1', 1, 'r3-1', 1), L('r3-2', 2, 'r2-2', 2), L('r3-1', 5, 'isp', 0, { outside: 'ISP' }), L('r1-2', 6, 'r2-1', 6)];

describe('rows of racks', () => {
  const built = buildScene({ racks: [rack('r1', 'a'), rack('r2', 'gone'), rack('r3', 'b')], links, room, floor: true });
  built.root.updateMatrixWorld(true);

  it('stands every row in its place, facing the way it is turned', () => {
    const port = (d: string) => devicePortWorld(built.registry, d, 0)!;
    expect(built.registry.racks.r2!.row).toBe(0); // its row no longer exists
    expect(port('r1-1').z).toBeGreaterThan(-1.2);
    expect(port('r1-1').z).toBeLessThan(port('r3-1').z);
    expect(port('r3-1').z).toBeLessThan(1.2);
  });
  it('keeps one cable per link, in the order of the links', () => {
    expect(built.registry.cables.slice(0, 5).map((c) => c.meta.ends?.map((e) => e?.dev ?? null))).toEqual([['r1-1', 'r1-2'], ['r1-1', 'r3-1'], ['r3-2', 'r2-2'], ['r3-1', null], ['r1-2', 'r2-1']]);
  });
  it('joins both halves of a cable between rows without a gap, and counts its whole length', () => {
    for (const k of [1, 2]) {
      const c = built.registry.cables[k]!, ends = [c.mesh, ...c.serviceLoops].filter((m) => m.name.startsWith('cable-')).map((m) => (m.userData.routePoints as THREE.Vector3[]).map((p) => m.localToWorld(p.clone())));
      expect(ends).toHaveLength(2);
      expect(ends[0]!.at(-1)!.distanceTo(ends[1]!.at(-1)!)).toBeLessThan(0.001);
      expect(c.length).toBeCloseTo(ends.reduce((s, pts) => s + pts.slice(1).reduce((m, p, i) => m + p.distanceTo(pts[i]!), 0), 0), 1);
      expect(c.stockLengthM!).toBeGreaterThanOrEqual(c.length);
    }
  });
  it('keeps cables on the shared tray apart', () => {
    const runs = built.registry.cables.slice(0, 5).map((c) => [c.mesh, ...c.serviceLoops].filter((m) => m.name.startsWith('cable-'))
      .flatMap((m) => (m.userData.routePoints as THREE.Vector3[]).map((p) => m.localToWorld(p.clone()))).filter((p) => p.y > built.trayY + 0.06));
    expect(runs.map((r) => r.length > 0)).toEqual([false, true, true, true, false]);
    runs.forEach((a, i) => runs.slice(i + 1).forEach((b) => { for (const p of a) for (const q of b) expect(p.distanceTo(q)).toBeGreaterThan(0.006); }));
  });
  it('goes over the side rail of a tray and lies on its rungs, never through either', () => {
    for (const c of built.registry.cables.slice(0, 5)) for (const m of [c.mesh, ...c.serviceLoops].filter((q) => q.name.startsWith('cable-'))) {
      const pts = new THREE.CatmullRomCurve3(m.userData.routePoints as THREE.Vector3[], false, 'centripetal').getSpacedPoints(1500); // in the frame of its row
      const near = pts.filter((p) => Math.abs(p.y - built.trayY) < 0.07 && Math.abs(p.x) < 0.75); // above the racks, clear of the tray across the row ends
      for (const p of near) {
        if (Math.abs(Math.abs(p.z) - 0.14) < 0.004) expect(p.y - c.radiusM).toBeGreaterThan(built.trayY + 0.024);
        if (Math.abs(p.z) < 0.13) expect(p.y - c.radiusM).toBeGreaterThan(built.trayY - 0.0125);
      }
    }
  });
  it('brings a row to the front and the room back', () => {
    const before = devicePortWorld(built.registry, 'r3-1', 0)!;
    built.stand!(1);
    const front = devicePortWorld(built.registry, 'r3-1', 0)!;
    expect(front.z).toBeGreaterThan(0.2);
    expect(Math.abs(front.x - built.registry.racks.r3!.x)).toBeLessThan(0.3);
    built.stand!(null);
    expect(devicePortWorld(built.registry, 'r3-1', 0)!.distanceTo(before)).toBeLessThan(1e-6);
  });
  it('perforates the tiles in front of each row only', () => {
    const cold: number[] = [];
    built.root.traverse((o) => { if (o.name === 'cold-aisle-tiles') cold.push(o.position.z); });
    expect(cold).toHaveLength(2);
    for (const z of cold) expect(Math.abs(z)).toBeLessThan(0.7);
    disposeScene(built);
  });
});

describe('row plan', () => {
  const size = { w: 1.3, d: 1.1 }, sizes = (r: SiteRoom): RowSize[] => r.rows!.map((q) => ({ ...size, z: q.z, turn: q.turn }));
  it('adds rows that face each other, then back to back, and makes the room deep enough', () => {
    let r = defaultRoom(size), s: RowSize[] = [size];
    for (const id of ['b', 'c', 'd']) { r = withRow(r, s, id); s = sizes(r); }
    expect(r.rows!.map((q) => q.turn)).toEqual([0, 180, 0, 180]);
    s.forEach((_, i) => expect(rowProblem(r, s, i)).toBeNull());
    for (const q of r.rows!) expect(Math.abs(q.z / 0.6 - Math.round(q.z / 0.6))).toBeLessThan(1e-6);
  });
  it('widens the room for a longer row, and what hangs on a side wall stays on it', () => {
    const r: SiteRoom = { ...defaultRoom(size), width_m: 4.8, items: [{ id: 'a', kind: 'ats', x: -2.3, z: 0, turn: 90 }, { id: 'g', kind: 'genset', x: 3.85, z: 0, turn: 0 }, { id: 'u', kind: 'ups', x: 0, z: -1.5, turn: 0 }] };
    expect(wideEnough(r, 1.3)).toBe(r);
    const wide = wideEnough(r, 5.5);
    expect(wide.width_m).toBe(8.4);
    expect(wide.items.map((i) => i.x)).toEqual([-4.1, 5.65, 0]);
    expect(itemProblem(wide, wide.items[0]!, [])).toBeNull();
    expect(itemProblem(wide, wide.items[1]!, [])).toBeNull();
  });
  it('names what is wrong with a row, and keeps equipment out of every aisle', () => {
    const r = withRow(defaultRoom(size), [size], 'b'), s = sizes(r);
    expect(rowProblem(r, [s[0]!, { ...s[1]!, z: s[0]!.z! + 1.8 }], 1)).toMatch(/in front/);
    expect(rowProblem(r, [s[0]!, { ...s[1]!, z: s[0]!.z! + 0.6 }], 1)).toMatch(/overlaps/);
    expect(rowProblem(r, [s[0]!, { ...s[1]!, z: 20 }], 1)).toMatch(/out of the room/);
    expect(itemProblem(r, { id: 'u', kind: 'ups', x: 0, z: s[1]!.z!, turn: 0 }, s)).toMatch(/inside a rack/);
    expect(itemProblem(r, { id: 'u', kind: 'ups', x: 0, z: (s[0]!.z! + s[1]!.z!) / 2, turn: 0 }, s)).toMatch(/aisle/);
  });
});

describe('a cable on its way to the tray', () => {
  it('never crosses the back of the rack in mid-air: it goes up on the side it climbed', () => {
    const many = Array.from({ length: 4 }, (_, i) => L('r1-1', i, 'r3-1', i)).concat(Array.from({ length: 4 }, (_, i) => L('r1-2', 6 + i, 'r3-2', 6 + i)));
    const built = buildScene({ racks: [rack('r1', 'a'), rack('r3', 'a')], links: many, room: null });
    for (const c of built.registry.cables) for (const p of c.curve.getSpacedPoints(300)) {
      const r = Object.values(built.registry.racks).find((q) => Math.abs(p.x - q.x) < q.w / 2);
      if (r && p.y < r.h && p.z < 0) expect(Math.abs(p.x - r.x), c.meta.name).toBeGreaterThan(c.mediaKey.startsWith('pwr') ? 0.06 : 0.1); // a mains cord starts at a supply 13 cm out and hangs a little to the side
    }
    disposeScene(built);
  }, 30_000); // routes and separates every cable: over the 5 s default when the whole suite loads the machine
});

describe('power below the raised floor', () => {
  it('leaves every rack PDU for the UPS, and shows through the tiles on request', () => {
    const items = [{ id: 'u', kind: 'ups' as const, x: 2, z: 1.8, turn: 0 as const }, { id: 's', kind: 'ats' as const, x: 1.5, z: -2.9, turn: 0 as const }];
    const built = buildScene({ racks: [rack('r1', 'a'), rack('r3', 'a')], links: [], floor: true, room: { width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items } });
    const cables = built.hall.getObjectByName('floor-power-cables') as THREE.Mesh, box = new THREE.Box3().setFromObject(cables), r1 = Object.values(built.registry.racks)[0]!;
    expect(box.min.y).toBeGreaterThan(-0.486);
    expect(box.max.y).toBeGreaterThan(r1.h * 0.11 - 0.02); // up to the underside of the PDUs
    const names: string[] = [];
    applyUnderfloor(built.hall, true);
    built.hall.traverse((o) => { if (o.name === 'floor-power-label' && o.visible) names.push('x'); });
    expect(names).toHaveLength(3); // UPS, transfer switch, and the four rack leads together
    const tile = (built.hall.getObjectByName('floor-tiles') as THREE.Mesh).material as THREE.MeshStandardMaterial;
    expect(tile.opacity).toBeLessThan(0.3);
    applyUnderfloor(built.hall, false);
    expect(tile.opacity).toBe(1);
    disposeScene(built);
  });
});
