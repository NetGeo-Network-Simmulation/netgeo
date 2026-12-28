import * as THREE from 'three';

/**
 * THE STANDARD FOR EVERY CABLE OF THE PHYSICAL PLANT. One place; no cable is drawn without passing it.
 *
 *  1. BEND   It never bends tighter than its class or its maker allows (`CABLE_SPEC`, `MEDIA`). Right behind a terminal a soft
 *            single conductor may be formed to half of that (LAPP H07V-K: 4 x OD in normal use, 2 x OD "careful bending").
 *  2. EASE   A bend begins and ends gradually. A rod has no corners: a jump from straight to round only happens in a clamp.
 *  3. FREE   Between two supports it lies as its weight, stiffness and coil set put it (`cablePhysics.ts`), never dead straight,
 *            unless it hangs plumb. Every support is a real part: plug, tie, ring, rung, tile, foam strip.
 *  4. SOLID  It goes through nothing: not a unit, a rail, a tray, nor another cable (`cableContact.ts`, rack3d.pierce/powerPierce tests).
 *  5. ROUTE  It takes the way a fitter would: to the side of the rack that is nearest, along it, and in again at its own height. It makes no
 *            detour, and no loop hangs in the open middle of the rack (`ROUTE`).
 *  6. LENGTH It is as long as it is sold, or cut for the route; what is over is wound up and tied (`cableTidy.ts`).
 *
 * How it is kept: `buildScene` hands every cable to `lieRight` before it is drawn, and `cableStandard.scene.test.ts` builds racks with
 * every kind of device NetGeo has and fails on the first cable `cableFaults` complains about. A new device or a new route therefore
 * needs no check of its own; a new KIND of cable needs a row in `CABLE_SPEC` and `CABLE_BODIES`.
 */
export const RULES = {
  /** Share of the least radius that still counts (sampling reads some 4 % tight). Patch cords give way where they touch. */
  bend: 0.95, soft: 0.7,
  /** ... and in the first `form` metres behind a terminal. */
  atTerminal: 0.5, form: 0.055,
  /** Most the curvature may change over one centimetre, as a share of 1 / least radius. */
  ease: 0.65,
  /** Longest stretch without any curve, metres. */
  straight: 0.24,
} as const;

/** NetGeo's own limits (no standard gives one inside a rack): how far a dressed cable may hang below its lower end, and how much longer it may
 *  be than the shortest way round either side of the rack, metres. Spare length that is wound up or folded in a manager does not count. */
export const ROUTE = { hang: 0.16, detour: 0.6 } as const;

/** A cable with both ends in the rack at `x`: how far it hangs below its lower end, and what it is longer than the shortest way by a side lane. */
export function routeOf(curve: THREE.Curve<THREE.Vector3>, x: number, half = 0.25): { hang: number; detour: number } {
  const p = curve.getSpacedPoints(120), a = p[0]!, b = p.at(-1)!;
  const by = (s: number) => Math.abs(a.x - x - s * half) + Math.abs(b.x - x - s * half);
  return { hang: Math.min(a.y, b.y) - Math.min(...p.map((q) => q.y)), detour: curve.getLength() - Math.min(by(-1), by(1)) - Math.abs(a.y - b.y) - Math.abs(a.z - b.z) };
}

export interface StandardCable {
  curve: THREE.Curve<THREE.Vector3>;
  mediaKey: string;
  minBendM?: number;
  /** Where something holds it in line: a tie, a ring, a tray. */
  tied?: (p: THREE.Vector3) => boolean;
}
export interface Fault { rule: 'bend' | 'ease' | 'free'; /** Sample it is at, one per `STEP`. */ at: number; p: THREE.Vector3; value: number; limit: number }

export const STEP = 0.01;
const soft = (media: string) => !media.startsWith('pwr');
/** Single conductors, which are bent by hand where they are made off; a mains cord comes out of a moulded sleeve. */
const FORMED = /^pwr(DC|DCrtn|BatP|BatN|PE)$/;
/** Curvature vector per sample; its length is 1 / radius. */
function curvature(p: readonly THREE.Vector3[]): number[] {
  const out = [0];
  for (let i = 1; i < p.length - 1; i++) {
    const a = p[i - 1]!, b = p[i]!, c = p[i + 1]!, ab = a.distanceTo(b), bc = b.distanceTo(c), ac = a.distanceTo(c);
    out.push((2 * a.clone().sub(b).cross(c.clone().sub(b)).length()) / Math.max(1e-12, ab * bc * ac));
  }
  return [...out, 0];
}

export const cableFaults = (c: StandardCable) => measure(c).filter((f) => (f.rule === 'bend' ? f.value < f.limit : f.value > f.limit));
/** The worst place of a cable for each rule, whether it is a fault or not. */
function measure(c: StandardCable): Fault[] {
  const length = c.curve.getLength(), n = Math.max(6, Math.round(length / STEP)), p = c.curve.getSpacedPoints(n), k = curvature(p), least = c.minBendM ?? 0.02, out: Fault[] = [];
  const share = soft(c.mediaKey) ? RULES.soft : RULES.bend, plug = 2;
  const worst: Partial<Record<Fault['rule'], Fault>> = {};
  const note = (f: Fault) => { const w = worst[f.rule]; if (!w || (f.rule === 'bend' ? f.value / f.limit < w.value / w.limit : f.value > w.value)) worst[f.rule] = f; };
  let run = 0;
  for (let i = plug; i <= n - plug; i++) {
    const far = (Math.min(i, n - i) * length) / n, near = far < RULES.form && FORMED.test(c.mediaKey), radius = 1 / Math.max(1e-6, k[i]!), limit = least * (near ? RULES.atTerminal : share);
    note({ rule: 'bend', at: i, p: p[i]!, value: radius, limit });
    const jump = Math.abs(k[i]! - k[i - 1]!) * least;
    if (!near && !soft(c.mediaKey) && i > plug) note({ rule: 'ease', at: i, p: p[i]!, value: jump, limit: RULES.ease });
    const way = p[i + 1]?.clone().sub(p[i]!).normalize();
    run = way && k[i]! < 0.12 && Math.abs(way.y) < 0.985 && !c.tied?.(p[i]!) ? run + STEP : 0;
    note({ rule: 'free', at: i, p: p[i]!, value: run, limit: RULES.straight });
  }
  for (const f of Object.values(worst)) out.push(f);
  return out;
}

/** How far over the limit its worst fault is; up to 1 it meets the standard. */
export const badness = (c: StandardCable) => Math.max(0, ...measure(c).map((f) => (f.rule === 'bend' ? f.limit / f.value : f.value / f.limit)));

/** The same cable with every kink and corner drawn out into the widest curve that takes: the stretch round the fault is relaxed, a little
 *  further each time, until the rule is met. Plugs, and what is tied, stay where they are. `depth`: how far a point is inside something solid. */
export function lieRight<T extends StandardCable>(c: T, depth: (p: THREE.Vector3) => number = () => 0): THREE.Curve<THREE.Vector3> {
  let curve = c.curve, best = c.curve, least = Infinity;
  if (soft(c.mediaKey)) return curve; // patch cords have their own way of making room (cableContact.ts)
  const fine = 0.004;
  for (let round = 0; round < 7; round++) {
    const faults = cableFaults({ ...c, curve }).filter((f) => f.rule !== 'free');
    if (!faults.length) return curve;
    const bad = Math.max(...faults.map((f) => (f.rule === 'bend' ? f.limit / f.value : f.value / f.limit)));
    if (bad < least) { least = bad; best = curve; } else if (bad > least * 1.3) break; // smoothing a loop too far closes it
    const length = curve.getLength(), n = Math.ceil(length / fine), p = curve.getSpacedPoints(n), was = p.map((q) => q.clone()), hold = Math.ceil(0.012 / fine);
    for (const f of faults) {
      const mid = Math.round((f.at * STEP) / fine), half = Math.round(((c.minBendM ?? 0.02) * (0.7 + round * 0.35)) / fine) + 4;
      const from = Math.max(hold, mid - half), to = Math.min(n - hold, mid + half);
      for (let it = 0; it < 30 + 20 * round; it++) for (let i = from; i <= to; i++) if (!c.tied?.(was[i]!)) p[i]!.lerp(p[i - 1]!.clone().add(p[i + 1]!).multiplyScalar(0.5), 0.5);
    }
    if (p.some((q, i) => q.distanceToSquared(was[i]!) > 1e-9 && depth(q) > depth(was[i]!) + 2e-4)) break; // better a tight bend than one through a unit
    curve = new THREE.CatmullRomCurve3(p, false, 'centripetal');
  }
  return best;
}
