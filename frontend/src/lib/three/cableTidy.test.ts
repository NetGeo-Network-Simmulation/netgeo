import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { STOCK_BY_MEDIA, coilCurve, coilSpec, lengthFor, splitSides, stockFor } from './cableTidy';

describe('cable tidying', () => {
  it('buys the shortest length on sale that reaches', () => {
    expect([stockFor('cat6a', 1.1), stockFor('dac', 0.3), stockFor('aoc', 3.2), stockFor('os2', 3.2)]).toEqual([1.5, 1, 5, 5]);
    expect(stockFor('dac', 12)).toBeUndefined(); // no such DAC exists
    expect(stockFor('coax', 2)).toBeUndefined(); // cut on site
    for (const s of Object.values(STOCK_BY_MEDIA)) expect([...s].sort((a, b) => a - b)).toEqual([...s]);
  });

  it('takes a factory cord, and has odd lengths of twisted pair crimped on site', () => {
    expect(lengthFor('cat6a', 1.1)).toEqual({ m: 1.5, onSite: false });
    expect(lengthFor('cat6a', 12.2)).toEqual({ m: 13, onSite: false });
    expect(lengthFor('cat6a', 0.2)).toEqual({ m: 0.25, onSite: true }); // shorter than any cord on sale
    expect(lengthFor('cat6a', 31)).toEqual({ m: 32, onSite: true }); // a 35 m cord would leave 4 m over
    expect(lengthFor('cat6a', 80).onSite).toBe(true);
    expect(lengthFor('cat6a', 1.1, 1.3)).toEqual({ m: 1.3, onSite: true }); // somebody chose a length nobody sells
    expect(lengthFor('os2', 12)).toEqual({ m: 15, onSite: false }); // fibre comes with its ends on
  });

  it('coils the spare in whole turns, never tighter than the bend limit, and accounts for every metre', () => {
    for (const spare of [0.1, 0.3, 0.6, 1.4, 4, 12]) {
      const c = coilSpec(spare, 0.024, 0.003);
      if (!c) { expect(spare).toBeLessThan(0.3); continue; }
      expect(c.radiusM).toBeGreaterThanOrEqual(0.04);
      expect(c.usedM).toBeLessThanOrEqual(spare + 1e-9);
      expect(spare - c.usedM).toBeLessThan(0.27);
      const drawn = coilCurve(new THREE.Vector3(), new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0), c, 0.003).getLength();
      expect(drawn / c.usedM).toBeGreaterThan(0.95);
      expect(drawn / c.usedM).toBeLessThan(1.12);
    }
    expect(coilSpec(2, 0.082, 0.0045, 0.182)!.radiusM).toBeGreaterThanOrEqual(0.091);
  });

  it('keeps one bundle on the preferred side and splits a bigger set at the true optimum', () => {
    const runs = Array.from({ length: 9 }, (_, id) => ({ id, left: ((id * 7) % 11) / 10, right: ((id * 5) % 9) / 10 }));
    expect(new Set(splitSides(runs, 1).values())).toEqual(new Set([1]));
    const cost = (left: (i: number) => boolean) => {
      const k = runs.filter((_, i) => left(i)).length;
      return runs.reduce((s, r, i) => s + (left(i) ? r.left : r.right), 0) + 0.3 * (Math.ceil(k / 4) + Math.ceil((9 - k) / 4));
    };
    const got = splitSides(runs, 1, 4, 0.3);
    let best = Infinity;
    for (let mask = 0; mask < 512; mask++) best = Math.min(best, cost((i) => (mask >> i) % 2 === 1));
    expect(cost((i) => got.get(i) === -1)).toBeCloseTo(best, 9);
  });
});
