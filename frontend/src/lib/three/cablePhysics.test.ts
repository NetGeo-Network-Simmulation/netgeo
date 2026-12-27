import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { CABLE_BODIES, CableSim, G, SET, cableBody, eiFromDroop, sagLength, settleCable } from './cablePhysics';

const V = (x: number, y = 0, z = 0) => new THREE.Vector3(x, y, z);
const len = (p: THREE.Vector3[]) => p.reduce((s, q, i) => (i ? s + q.distanceTo(p[i - 1]!) : 0), 0);
const ends = (i: number, last: number) => i === 0 || i === last;
const clampedStart = (i: number) => i < 2;
const limp = { massPerM: 0.045, ei: 1e-9, radiusM: 0.003 };

/** Independent reference: EI θ'' = w (L - s) cos θ, clamped level at s = 0, free at L, solved by shooting on θ'(0). */
function elasticaDroop(w: number, ei: number, L: number) {
  const run = (k0: number) => {
    let th = 0, k = k0, y = 0; const n = 20000, d = L / n;
    for (let i = 0; i < n; i++) { k -= (-w * (L - (i + 0.5) * d) * Math.cos(th) / ei) * d; th += k * d; y += Math.sin(th) * d; }
    return { k, y };
  };
  let lo = -200, hi = 0;
  for (let i = 0; i < 60; i++) { const mid = (lo + hi) / 2; if (run(mid).k < 0) lo = mid; else hi = mid; }
  return -run((lo + hi) / 2).y;
}

describe('cable physics against known solutions', () => {
  it('a limp cable hangs in a catenary', () => {
    const D = 1, L = 1.3, p = settleCable({ start: [V(0), V(0.5, -0.4), V(D)], lengthM: L, body: limp, held: ends, nodes: 60 }, 1500);
    let lo = 0.05, hi = 5; // 2 a sinh(D / 2a) = L
    for (let i = 0; i < 80; i++) { const a = (lo + hi) / 2; if (2 * a * Math.sinh(D / (2 * a)) > L) lo = a; else hi = a; }
    const sag = lo * (Math.cosh(D / (2 * lo)) - 1);
    expect(-Math.min(...p.map((q) => q.y)) / sag).toBeCloseTo(1, 2);
    expect(len(p) / L).toBeCloseTo(1, 2);
  });

  it('a stiff cantilever droops w L^4 / 8 EI, and that droop gives the stiffness back', () => {
    const body = { massPerM: 0.045, ei: 0.05, radiusM: 0.003 }, L = 0.4;
    const droop = -settleCable({ start: [V(0), V(L)], body, held: clampedStart, nodes: 40 }, 3000).at(-1)!.y;
    const h = L / 40, free = L - h / 2; // the clamp ends between the two held nodes
    expect(droop / ((0.045 * G * free ** 4) / (8 * body.ei))).toBeCloseTo(1, 1);
    expect(eiFromDroop(0.045, free, droop) / body.ei).toBeCloseTo(1, 1);
  });

  it('a patch cord bending under its own weight follows the heavy elastica', () => {
    const body = CABLE_BODIES.cat6a!, L = 0.35, n = 70;
    const droop = -settleCable({ start: [V(0), V(L)], body, held: clampedStart, nodes: n }, 3000).at(-1)!.y;
    const free = L - L / n / 2;
    expect(droop / elasticaDroop(body.massPerM * G, body.ei, free)).toBeCloseTo(1, 1);
    expect(droop).toBeGreaterThan(0.15);
  });

  it('a cable out of its coil lies in a weak helix of f R, a tied one much less', () => {
    const body = { ...CABLE_BODIES.pwrA!, massPerM: 1e-4 }, R = body.radiusM * 30, L = 4 * Math.PI * R, off = (p: THREE.Vector3[]) => Math.max(...p.map((q) => Math.hypot(q.y, q.z)));
    const room = { start: [V(0), V(L)], lengthM: L * (1 + SET ** 2 / 2), body, nodes: 80, phase: 0.7 }; // what a helix is longer than its axis
    const sim = new CableSim({ ...room, held: ends }, 1);
    for (let i = 0; i < 400; i++) sim.step(0.3);
    expect(off(sim.points()) / (SET * R)).toBeGreaterThan(0.7);
    expect(off(sim.points()) / (SET * R)).toBeLessThan(2.6); // its ends stay on the axis
    const tied = new CableSim({ ...room, held: (i) => i % 8 === 0 }, 1);
    for (let i = 0; i < 400; i++) tied.step(0.3);
    expect(off(tied.points())).toBeLessThan(off(sim.points()) / 2);
  });

  it('falls at g while nothing holds it', () => {
    const sim = new CableSim({ start: [V(0, 2), V(0.5, 2)], body: limp, held: () => false, nodes: 20 });
    for (let i = 0; i < 24; i++) sim.step(0);
    expect((2 - sim.points()[10]!.y) / (0.5 * G * 0.4 ** 2)).toBeCloseTo(1, 1);
  });

  it('lies on the floor and stays out of a chassis', () => {
    const lo = [0.2, 0.3, -1] as const, hi = [0.5, 0.4, 1] as const;
    const p = settleCable({ start: [V(0, 0.8), V(0.7, 0.8), V(0.9, 0.8)], lengthM: 1.4, body: CABLE_BODIES.cat6a!, held: clampedStart, floorY: 0, obstacles: [{ lo, hi }], nodes: 70 }, 1500);
    expect(Math.min(...p.map((q) => q.y))).toBeGreaterThan(0);
    expect(p.some((q) => q.x > lo[0] && q.x < hi[0] && q.y > lo[1] && q.y < hi[1])).toBe(false);
    expect(len(p) / 1.4).toBeCloseTo(1, 2);
  });

  it('construction gives plausible weights and the span below which cables hardly sag', () => {
    expect(CABLE_BODIES.pwrA!.massPerM).toBeGreaterThan(0.06); // H05VV-F 3G1.0 is sold at roughly 70-90 kg/km
    expect(CABLE_BODIES.pwrA!.massPerM).toBeLessThan(0.1);
    for (const b of Object.values(CABLE_BODIES)) expect(sagLength(b)).toBeGreaterThan(0.03);
    expect(cableBody(0.01, 0, 0).ei / cableBody(0.005, 0, 0).ei).toBeCloseTo(16, 6);
  });
});
