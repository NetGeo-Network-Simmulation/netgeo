import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { deepestOverlap, solidCables, type SolidCable } from './cableContact';

const line = (a: [number, number, number], b: [number, number, number], radiusM = 0.003): SolidCable => ({ curve: new THREE.LineCurve3(new THREE.Vector3(...a), new THREE.Vector3(...b)), radiusM });

describe('solid cables', () => {
  it('lifts crossing cables over each other in a shallow arc, plugs untouched', () => {
    const cables = [line([-0.2, 0, 0], [0.2, 0, 0]), line([0, -0.2, 0], [0, 0.2, 0]), line([-0.15, -0.15, 0.001], [0.15, 0.15, 0.001])];
    expect(deepestOverlap(cables).depth).toBeGreaterThan(0.005);
    const out = solidCables(cables);
    expect(deepestOverlap(cables.map((c, k) => ({ ...c, curve: out[k]! }))).depth).toBeLessThan(0.0008);
    out.forEach((c, k) => {
      expect(c.getPoint(0).distanceTo(cables[k]!.curve.getPoint(0))).toBeLessThan(1e-9);
      const p = c.getSpacedPoints(60); // no kink: the turn over any 12 mm stays small
      for (let i = 2; i < p.length; i++) expect(p[i]!.clone().sub(p[i - 1]!).angleTo(p[i - 1]!.clone().sub(p[i - 2]!))).toBeLessThan(0.35);
    });
  });
  it('leaves cables that do not touch exactly as they were, and moves only the free one of a pair', () => {
    const apart = [line([0, 0, 0], [0.3, 0, 0]), line([0, 0.01, 0], [0.3, 0.01, 0])];
    expect(solidCables(apart).every((c, k) => c === apart[k]!.curve)).toBe(true);
    const fixed = { ...line([-0.2, 0, 0], [0.2, 0, 0]), fixed: true }, out = solidCables([fixed, line([0, -0.2, 0.001], [0, 0.2, 0.001])]);
    expect(out[0]).toBe(fixed.curve);
    expect(out[1]!.getPointAt(0.5).z).toBeGreaterThan(0.005);
  });
});
