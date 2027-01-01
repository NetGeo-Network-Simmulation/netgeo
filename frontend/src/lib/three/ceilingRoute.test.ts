import { describe, expect, it } from 'vitest';
import { HOOK_SIZES, HOOK_SPAN, planCeiling, type CeilingDrop, type CeilingSource } from './ceilingRoute';

const D = 0.0074;
const drop = (cable: number, x: number, z: number, wall = false): CeilingDrop => ({ cable, x, z, wall });
const beside = (drops: CeilingDrop[], z = 0, half = 0.65): CeilingSource => ({ drops, risers: [{ x: -half, z: z + 0.09, out: -1 }, { x: half, z: z + 0.09, out: 1 }] });
const OFFICE = [[-4, -3], [0, -3], [4, -3], [-4, 1.5], [0, 2.4], [4, 1.5], [-2, 4], [3, 4]].map(([x, z], i) => drop(i, x!, z!));

type P = { x: number; z: number };
const crosses = (a: P, b: P, c: P, d: P) => {
  const side = (p: P, q: P, r: P) => (q.x - p.x) * (r.z - p.z) - (q.z - p.z) * (r.x - p.x);
  return side(a, b, c) * side(a, b, d) < -1e-12 && side(c, d, a) * side(c, d, b) < -1e-12;
};
const length = (p: P[]) => p.slice(1).reduce((m, q, i) => m + Math.hypot(q.x - p[i]!.x, q.z - p[i]!.z), 0);

describe('cables above the ceiling', () => {
  it('reaches every device, in straight runs square to the building', () => {
    const { ways } = planCeiling([beside(OFFICE)], D);
    expect(ways.size).toBe(OFFICE.length);
    for (const d of OFFICE) {
      const p = ways.get(d.cable)!.points, end = ways.get(d.cable)!.down;
      expect(Math.hypot(end.x - d.x, end.z - d.z)).toBeLessThan(0.01);
      for (let i = 1; i < p.length; i++) expect(Math.min(Math.abs(p[i]!.x - p[i - 1]!.x), Math.abs(p[i]!.z - p[i - 1]!.z))).toBeLessThan(1e-6);
      expect(length(p)).toBeLessThan((Math.abs(end.x) + Math.abs(end.z) + 1) * 2);
    }
  });

  it('lays the cables in an order in which none crosses another in the same layer', () => {
    for (const drops of [OFFICE, [...OFFICE, ...OFFICE.map((d) => ({ ...d, cable: d.cable + 20 }))]]) {
      const ways = [...planCeiling([beside(drops)], D).ways.values()];
      for (const [i, a] of ways.entries()) for (const b of ways.slice(i + 1)) {
        if (Math.abs(a.high - b.high) > D) continue;
        for (let k = 1; k < a.points.length; k++) for (let n = 1; n < b.points.length; n++) expect(crosses(a.points[k - 1]!, a.points[k]!, b.points[n - 1]!, b.points[n]!), `${i}`).toBe(false);
      }
    }
  });

  it('shares one pathway instead of a run for each, and has a hook at least every 1.5 m', () => {
    const { ways, hooks, metres } = planCeiling([beside(OFFICE)], D);
    expect(metres).toBeLessThan([...ways.values()].reduce((m, w) => m + length(w.points), 0) * 0.7);
    for (const w of ways.values()) for (let i = 1; i < w.points.length; i++) {
      const a = w.points[i - 1]!, b = w.points[i]!, len = Math.hypot(b.x - a.x, b.z - a.z), at = [0, len];
      for (const h of hooks) {
        const t = ((h.x - a.x) * (b.x - a.x) + (h.z - a.z) * (b.z - a.z)) / len;
        if (t > 0 && t < len && Math.abs((h.x - a.x) * (b.z - a.z) - (h.z - a.z) * (b.x - a.x)) / len < 0.06) at.push(t);
      }
      at.sort((p, q) => p - q);
      for (let k = 1; k < at.length; k++) expect(at[k]! - at[k - 1]!).toBeLessThan(HOOK_SPAN + 0.02);
      if (len > 0.5) expect(at.length, 'a hook on every run').toBeGreaterThan(2);
    }
    expect(hooks.every((h) => h.cables * D ** 2 <= 0.25 * h.size ** 2 + 1e-9)).toBe(true);
    expect(hooks.some((h) => h.size === HOOK_SIZES[1])).toBe(true); // eight cables fill more than a quarter of the smallest
  });

  it('climbs clear of a device above the rack, and only walls do without the spare loop', () => {
    const { risers, ways } = planCeiling([beside([drop(0, 0.65, 0.1), drop(1, -3, 2), drop(2, 3, -2.7, true)])], D);
    expect(risers[0]!.x).toBeLessThan(0);
    expect(ways.get(1)!.loop).not.toBeNull();
    expect(ways.get(2)!.loop).toBeNull();
  });

  it('serves several rows of racks by one main run', () => {
    const rows = [beside(OFFICE.slice(0, 4), -2), beside(OFFICE.slice(4), 2)], { ways, risers, metres } = planCeiling(rows, D);
    expect(ways.size).toBe(8);
    expect(risers).toHaveLength(2);
    expect(metres).toBeLessThanOrEqual(planCeiling([rows[0]!], D).metres + planCeiling([rows[1]!], D).metres);
  });

  it('reaches every device with no stretch unheld, in any room', () => {
    let s = 7;
    const r = () => (s = (s * 16807) % 2147483647) / 2147483647;
    for (let t = 0; t < 300; t++) {
      const w = 3 + r() * 25, d = 3 + r() * 18, n = 1 + Math.floor(r() * 14), rows = Math.min(n, 1 + Math.floor(r() * 3));
      const drops = Array.from({ length: n }, (_, i) => { const wall = r() < 0.2; return drop(i, wall ? -w / 2 : (r() - 0.5) * (w - 0.4), (r() - 0.5) * (d - 0.4), wall); });
      const { ways, hooks } = planCeiling(Array.from({ length: rows }, (_, k) => beside(drops.filter((q) => q.cable % rows === k), k * 2.2 - 2, 0.3 + r() * (w / 2 - 0.8))), D);
      expect(ways.size).toBe(n);
      for (const { points: p } of ways.values()) for (let i = 1; i < p.length; i++) {
        const a = p[i - 1]!, b = p[i]!, len = Math.hypot(b.x - a.x, b.z - a.z), at = [0, len];
        for (const h of hooks) {
          const u = ((h.x - a.x) * (b.x - a.x) + (h.z - a.z) * (b.z - a.z)) / len;
          if (u > 0 && u < len && Math.abs((h.x - a.x) * (b.z - a.z) - (h.z - a.z) * (b.x - a.x)) / len < 0.06) at.push(u);
        }
        at.sort((x, y) => x - y);
        expect(Math.max(...at.slice(1).map((v, k) => v - at[k]!)), `room ${t}`).toBeLessThan(HOOK_SPAN + 0.05);
      }
    }
  });

  it('plans 200 access points at once', () => {
    const many = Array.from({ length: 200 }, (_, i) => drop(i, (i % 20) * 2.5 - 24, Math.floor(i / 20) * 5 - 23)), t = performance.now();
    expect(planCeiling([beside(many)], D).ways.size).toBe(200);
    expect(performance.now() - t).toBeLessThan(1500);
  });
});
