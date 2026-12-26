import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { PLENUM, RATED, RECTIFIERS, cableFor, lineAmps, powerRuns, rectifierAmps, type PduFeed } from './powerRuns';
import type { RoomItem, SiteRoom } from './roomPlan';

const item = (id: string, kind: RoomItem['kind'], x: number, z: number, turn: RoomItem['turn'] = 0, model?: string): RoomItem => ({ id, kind, x, z, turn, model });
const room = (items: RoomItem[]): SiteRoom => ({ width_m: 9.6, depth_m: 9.6, height_m: 2.7, walls: true, items });
/** `rows` rows of `n` racks, 0.7 m apart, their rear to the back wall. */
const feeds = (n: number, rows = 1): PduFeed[] => Array.from({ length: rows }, (_, r) => Array.from({ length: n }, (_, i) => (['A', 'B'] as const).map((side): PduFeed => ({
  rack: `${r}-${i}`, side, x: (i - (n - 1) / 2) * 0.7 + (side === 'A' ? 0.222 : -0.222), y: 0.22, z: r * 2.4 - 0.45, rear: -1, rearZ: r * 2.4 - 0.55 })))).flat(2);
const plant = [item('u', 'ups', 4.2, 1), item('s', 'ats', 2.5, -4.7), item('g', 'genset', 3.6, -6)];

describe('power cables under the floor', () => {
  it('takes the ratings from the equipment datasheets', () => {
    const { products } = JSON.parse(readFileSync(path.resolve(__dirname, '../../../../network/devices/room_equipment.json'), 'utf8')) as { products: { id: string; kind: string; rated_w?: number; efficiency?: number; rated_a?: number }[] };
    for (const p of products.filter((q) => ['ups', 'genset', 'ats'].includes(q.kind))) {
      expect(RATED[p.id], p.id).toEqual(p.kind === 'ats' ? { a: p.rated_a } : { w: p.rated_w, ...(p.efficiency ? { efficiency: p.efficiency } : {}) });
    }
  });

  it('feeds a rectifier shelf from the transfer switch, sized by the modules in it', () => {
    const text = readFileSync(path.resolve(__dirname, '../../../../network/devices/packs/power/modules/power-modules.json'), 'utf8');
    const all: { part?: string; power_source?: { rated_w: number; efficiency_points: { eta: number }[] } }[] = [];
    JSON.parse(text, (_, v) => { if (v && typeof v === 'object' && v.part) all.push(v); return v; });
    for (const r of Object.values(RECTIFIERS)) {
      const sheet = all.find((p) => p.part === r.part)!.power_source!;
      expect([r.w, r.efficiency]).toEqual([sheet.rated_w, sheet.efficiency_points[0]!.eta]);
    }
    expect(cableFor(rectifierAmps(RECTIFIERS['chassis-vertiv-netsure-7100-17k5']!), 5)?.size).toBe('5G4');
    const { runs } = powerRuns(room(plant), [{ ...feeds(1)[0]!, rectifier: 'chassis-delta-dps-2900b-48-3', reach: 0.3 }], -4.8);
    expect(runs.find((r) => r.rack)).toMatchObject({ from: '0-0 rectifier', to: 'Transfer switch', cable: { size: '5G2.5' }, shelf: { rear: -1, reach: 0.3 } });
  });

  it('sizes a cable by the current it carries', () => {
    expect(cableFor(32, 3)?.size).toBe('3G6');
    expect(cableFor(lineAmps(80000 / 0.962), 5)?.size).toBe('5G25');
    expect(cableFor(lineAmps(120000 / 0.96), 5)?.size).toBe('5G50');
    expect(cableFor(lineAmps(26400, 0.8), 5)?.size).toBe('5G6');
    expect(cableFor(1000, 5)).toBeNull();
  });

  it('goes from the racks to the UPS, on to the transfer switch, the mains and the generator', () => {
    const { runs, left } = powerRuns(room(plant), feeds(3), -4.8);
    expect(left).toEqual([]);
    expect(runs.filter((r) => r.rack).map((r) => r.to)).toEqual(Array(6).fill('UPS'));
    expect(runs.filter((r) => !r.rack).map((r) => `${r.from} > ${r.to} ${r.cable.size}`)).toEqual(['UPS > Transfer switch 5G25', 'Transfer switch > Building mains 5G25', 'Generator > Transfer switch 5G6']);
  });

  it('finds a way for every cable of a transfer switch on a side wall', () => {
    const items = [item('u', 'ups', -2.4, 3.2), item('s', 'ats', 2.9, 0.6, 270), item('g', 'genset', 1.5, -6.2)];
    const { runs, left } = powerRuns({ ...room(items), width_m: 6 }, [...feeds(2, 3).map((f) => ({ ...f, z: f.z - 2.4, rearZ: f.rearZ - 2.4 })), { rack: 'dc', side: 'A', rectifier: 'chassis-delta-dps-2900b-48-3', x: 0.1, y: 0.7, z: 0.5, rear: -1, rearZ: 0.4 }], -4.8);
    expect(left).toEqual([]);
    expect(runs.filter((r) => r.to === 'Transfer switch' || r.from === 'Transfer switch')).toHaveLength(4);
  });

  it('splits A and B over two UPSs, and uses the mains when there is no UPS', () => {
    const two = powerRuns(room([...plant, item('v', 'ups', 4.2, 2.6)]), feeds(1), -4.8).runs.filter((r) => r.rack);
    expect(two.map((r) => r.feed! + r.to).sort()).toEqual(['AUPS 1', 'BUPS 2']);
    expect(powerRuns(room([]), feeds(1), -4.8).runs.map((r) => r.to)).toEqual(['Building mains', 'Building mains']);
  });

  it('keeps every cable in the space under the floor and out of the others', () => {
    const { runs, left } = powerRuns(room(plant), feeds(10, 2), -4.8);
    expect(left).toEqual([]);
    expect(runs).toHaveLength(43);
    const dense = runs.map((r) => ({ r: r.cable.odM / 2, p: r.pts.slice(1).flatMap((b, k) => Array.from({ length: 41 }, (_, j) => r.pts[k]!.map((v, q) => v + ((b[q]! - v) * j) / 40))) }));
    for (const c of dense) for (const p of c.p) expect(p[1]! - c.r).toBeGreaterThan(PLENUM.slab);
    for (let a = 0; a < dense.length; a++) for (let b = 0; b < a; b++) {
      const near = Math.min(...dense[a]!.p.map((p) => Math.min(...dense[b]!.p.map((q) => Math.hypot(p[0]! - q[0]!, p[1]! - q[1]!, p[2]! - q[2]!)))));
      expect(near, `${runs[a]!.from} / ${runs[b]!.from}`).toBeGreaterThan(dense[a]!.r + dense[b]!.r);
    }
  }, 30_000);
});
