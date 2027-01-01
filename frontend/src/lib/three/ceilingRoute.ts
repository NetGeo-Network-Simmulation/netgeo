// How the cables of the devices on the ceiling and the walls run above the ceiling, from a riser beside the racks.
// One pathway for all: a straight main run, with branches square to it, along the lines of the building. It lies in cable hooks
// (TIA-569: at most 1.5 m apart; one at every change of direction, 150 mm clear of the ceiling, filled to 25 %: TMU 27 05 29).
import * as THREE from 'three';

export const HOOK_SPAN = 1.5, CEILING_CLEAR = 0.15, HOOK_FILL = 0.25;
/** Bundle diameter a hook takes, metres (Panduit J-Pro JP131, JP2, JP4). */
export const HOOK_SIZES = [0.0333, 0.0508, 0.1016] as const;
/** What a cable drops between two hooks at the widest spacing. A drawing choice: no open source gives a figure. */
export const HOOK_SAG = 0.02;
/** Spare cable in one loop above the device: 0.44 m, within the 12-18 in of TIA's advice for the work area end. */
export const LOOP_R = 0.07;
const LOOP_AT = 0.25, CORNER = 0.15, SHORT = 0.25;

interface P { x: number; z: number }
export interface CeilingDrop extends P { cable: number; /** Goes down a wall, so needs no loop. */ wall: boolean }
/** Where cables may climb from a tray; `out` is the way the row's end faces. */
export interface Riser extends P { out: 1 | -1; /** Middle of the tray it climbs from. */ mid?: number }
export interface CeilingSource { risers: readonly Riser[]; drops: readonly CeilingDrop[] }
export interface CeilingHook extends P { /** Runs along x, otherwise along z. */ alongX: boolean; cables: number; size: number }
export interface CeilingWay { riser: Riser; /** From the riser to above the device, each at its own lane. */ points: P[]; /** Where it goes down: the cables of one device come together there, below the others. */ down: P; /** Above the lowest cable of the bundle: on the tray, and in the hooks. */ low: number; high: number; loop: number | null }
export interface CeilingPlan { ways: Map<number, CeilingWay>; hooks: CeilingHook[]; risers: Riser[]; /** Metres of pathway. */ metres: number }

const gap = (a: P, b: P) => Math.hypot(a.x - b.x, a.z - b.z);
const heading = (a: P, b: P): P => { const d = gap(a, b) || 1; return { x: (b.x - a.x) / d, z: (b.z - a.z) / d }; };
/** To the right of someone walking that way, seen from above. */
const right = (d: P): P => ({ x: -d.z, z: d.x });

/** The corners of one cable along a main run at `c`, or undefined where that run is no use from this riser. */
function corners(r: Riser, stub: number, d: P, alongX: boolean, c: number): P[] | undefined {
  const xs = r.x + r.out * stub;
  const pts: P[] = alongX
    ? Math.abs(c - r.z) < 1e-6 ? [r, { x: d.x, z: c }, d] : [r, { x: xs, z: r.z }, { x: xs, z: c }, { x: d.x, z: c }, d]
    : [r, { x: c, z: r.z }, { x: c, z: d.z }, d];
  if (!alongX && Math.abs(c - r.x) < SHORT) return undefined;
  return pts.filter((p, i) => !i || gap(p, pts[i - 1]!) > 1e-6).filter((p, i, all) => {
    if (!i || i === all.length - 1) return true;
    const a = heading(all[i - 1]!, p), b = heading(p, all[i + 1]!);
    return a.x * b.x + a.z * b.z < 0.9999; // no corner in the middle of a straight run
  });
}
const shortLegs = (pts: readonly P[]) => pts.slice(1).filter((p, i) => gap(p, pts[i]!) < SHORT).length;
const folds = (pts: readonly P[]) => pts.slice(2).some((p, i) => { const a = heading(pts[i]!, pts[i + 1]!), b = heading(pts[i + 1]!, p); return a.x * b.x + a.z * b.z < -0.05; });

/** A leg too short to turn into becomes a slant from half a metre before it, or to half a metre after it. */
function eased(pts: P[]): P[] {
  const out = [...pts];
  for (let i = out.length - 1; i > 1; i--) {
    const k = out[i - 1]!, prev = out[i - 2]!;
    if (gap(k, out[i]!) >= SHORT) continue;
    const d = heading(prev, k), room = gap(prev, k);
    if (room > 0.75) out[i - 1] = { x: k.x - d.x * 0.5, z: k.z - d.z * 0.5 };
    else {
      const next = out[i + 1], on = next && heading(out[i]!, next);
      if (on && gap(out[i]!, next) > 0.75) out.splice(i - 1, 2, { x: out[i]!.x + on.x * 0.5, z: out[i]!.z + on.z * 0.5 });
      else out.splice(i - 1, 1);
    }
  }
  return out;
}

/** All stretches of the corners' lines, joined where they overlap. */
function lines(ways: readonly P[][]) {
  const found = new Map<string, { alongX: boolean; at: number; legs: [number, number][] }>();
  for (const w of ways) for (let i = 1; i < w.length; i++) {
    const a = w[i - 1]!, b = w[i]!, alongX = Math.abs(a.z - b.z) < 1e-6;
    if (!alongX && Math.abs(a.x - b.x) > 1e-6) continue; // a slant hangs between the hooks at its ends
    const at = alongX ? a.z : a.x, key = `${alongX}:${at.toFixed(3)}`, leg = (alongX ? [a.x, b.x] : [a.z, b.z]).sort((p, q) => p - q) as [number, number];
    (found.get(key) ?? found.set(key, { alongX, at, legs: [] }).get(key)!).legs.push(leg);
  }
  return [...found.values()].map((l) => {
    const runs: [number, number][] = [];
    for (const [lo, hi] of [...l.legs].sort((p, q) => p[0] - q[0])) {
      const last = runs[runs.length - 1];
      if (last && lo <= last[1] + 1e-6) last[1] = Math.max(last[1], hi); else runs.push([lo, hi]);
    }
    return { ...l, runs };
  });
}
const metresOf = (ways: readonly P[][]) => lines(ways).reduce((m, l) => m + l.runs.reduce((s, [a, b]) => s + b - a, 0), 0);

/** Which of two cables from one riser lies further left: the one that turns left first, or right last. So none has to cross another. */
function leftFirst(a: readonly P[], b: readonly P[]): number {
  let from: P | undefined;
  const turn = (d: P, q: P) => d.x * q.z - d.z * q.x; // > 0: q is to the right
  for (let i = 1; i < Math.max(a.length, b.length); i++) {
    if (i >= a.length || i >= b.length) { // one is there, in the middle; the other goes on
      const [on, k] = i < a.length ? [a, 1] : [b, -1];
      return from ? k * turn(from, heading(on[i - 1]!, on[i]!)) : 0;
    }
    const da = heading(a[i - 1]!, a[i]!), db = heading(b[i - 1]!, b[i]!);
    if (Math.abs(turn(da, db)) > 1e-3 || da.x * db.x + da.z * db.z < 0) return from ? turn(from, da) - turn(from, db) : turn(db, da);
    const la = gap(a[i - 1]!, a[i]!), lb = gap(b[i - 1]!, b[i]!);
    if (Math.abs(la - lb) > 1e-3) {
      const [near, far, k] = la < lb ? [a, b, 1] : [b, a, -1];
      if (near[i + 1]) return k * turn(da, heading(near[i]!, near[i + 1]!));
      return far[i + 1] ? -k * turn(da, heading(far[i]!, far[i + 1]!)) : 0; // it ends in the middle: the other passes on the side it turns to
    }
    from = da;
  }
  return 0;
}

export function planCeiling(sources: readonly CeilingSource[], cableD: number): CeilingPlan {
  const drops = sources.flatMap((s) => s.drops), overhead = drops.filter((d) => !d.wall), pitch = cableD + 0.0004;
  const empty: CeilingPlan = { ways: new Map(), hooks: [], risers: [], metres: 0 };
  if (!drops.length) return empty;
  const starts = sources.flatMap((s) => s.risers);
  const mid = (v: number[]) => v.sort((a, b) => a - b)[v.length >> 1]!;
  const tries = [true, false].flatMap((alongX) => [...new Set([...drops, ...starts].map((p) => (alongX ? p.z : p.x)).concat(mid(drops.map((d) => (alongX ? d.z : d.x)))))].map((c) => ({ alongX, c })));
  type Pick = { cost: number; riser: Riser; ways: P[][] };
  let best: { cost: number; picked: Pick[] } | undefined;
  const each: (Pick | undefined)[] = sources.map(() => undefined); // or a main run for every row
  const total = (picked: readonly Pick[]) => metresOf(picked.flatMap((p) => p.ways)) + picked.reduce((m, p) => m + p.cost, 0) * 0.5;
  for (const { alongX, c } of tries) {
    const picked: Pick[] = [];
    for (const [i, s] of sources.entries()) {
      let own: Pick | undefined;
      for (const riser of s.risers) {
        const stub = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1].find((v) => s.drops.every((d) => Math.abs(d.x - riser.x - riser.out * v) >= SHORT)) ?? 0.3;
        const level = alongX && Math.abs(c - riser.z) < 0.3 ? riser.z : c, ways = s.drops.map((d) => corners(riser, stub, d, alongX, level));
        if (ways.some((w) => !w || folds(w))) continue;
        const all = ways as P[][];
        // the pathway is what costs work; cable counts for a fifth; no riser in front of a device
        const cost = metresOf(all) + all.reduce((m, w) => m + 0.2 * w.slice(1).reduce((l, p, i) => l + gap(p, w[i]!), 0) + 2 * shortLegs(w) + (folds(eased(w)) ? 20 : 0), 0) + (overhead.some((d) => gap(d, riser) < 0.45) ? 20 : 0);
        if (!own || cost < own.cost - 1e-9) own = { cost, riser, ways: all };
      }
      if (!own) continue;
      if (!each[i] || own.cost < each[i]!.cost) each[i] = own;
      picked.push(own);
    }
    if (picked.length < sources.length) continue;
    const cost = total(picked);
    if (!best || cost < best.cost - 1e-9) best = { cost, picked };
  }
  const apart = each.flatMap((p) => p ?? []);
  if (apart.length === sources.length && (!best || total(apart) < best.cost)) best = { cost: total(apart), picked: apart };
  if (!best) return empty;

  const size = (n: number) => HOOK_SIZES.find((d) => n * cableD ** 2 <= HOOK_FILL * d ** 2) ?? HOOK_SIZES[2];
  const ways = new Map<number, CeilingWay>(), middle: P[][] = [];
  let base = 0; // the bundle of each row lies on that of the one before it
  best.picked.forEach(({ riser, ways: own }, s) => {
    // those that set out the other way lie mirrored, so on the tray and the riser every cable still has a lane of its own
    const order = own.map((w, i) => ({ w: eased(w), full: w, d: sources[s]!.drops[i]!, side: Math.sign(w[1]!.x - w[0]!.x) === riser.out ? 1 : -1 }))
      .sort((a, b) => a.side - b.side || a.side * leftFirst(a.full, b.full));
    const wide = Math.max(1, Math.floor((size(drops.length) * 0.75) / pitch)), layers = Math.ceil(order.length / wide), cols = Math.ceil(order.length / layers);
    const laneOf = order.map((o, k) => o.side * (Math.floor(k / layers) - (cols - 1) / 2) * pitch);
    order.forEach(({ w, d, side }, k) => {
      middle.push(w);
      // where it comes down, the cables of one device lie round its middle
      const mates = order.flatMap((o, j) => (gap(o.d, d) < 0.02 ? [laneOf[j]!] : [])), lane = laneOf[k]!, last = lane - mates.reduce((a, b) => a + b, 0) / mates.length;
      const points = w.map((p, i) => {
        const a = right(heading(w[Math.max(0, i - 1)]!, w[Math.max(1, i)]!)), b = i < w.length - 1 ? right(heading(p, w[i + 1]!)) : a;
        const by = lane / (1 + a.x * b.x + a.z * b.z);
        return { x: p.x + (a.x + b.x) * by, z: p.z + (a.z + b.z) * by };
      });
      const aside = right(heading(w[w.length - 2]!, w[w.length - 1]!)), down = { x: d.x + aside.x * last, z: d.z + aside.z * last };
      const layer = k % layers, end = gap(w[w.length - 1]!, w[w.length - 2]!);
      ways.set(d.cable, { riser, points, down, low: layer * pitch, high: (base + (side > 0 ? layer : layers - 1 - layer)) * pitch, loop: d.wall || end < LOOP_AT + LOOP_R + 0.1 ? null : LOOP_R - lane });
    });
    base += layers;
  });

  const hooks: CeilingHook[] = [], ends = drops.filter((d) => !d.wall);
  for (const l of lines(middle)) for (const [lo, hi] of l.runs) {
    const spot = (v: number): P => (l.alongX ? { x: v, z: l.at } : { x: l.at, z: v });
    const clear = (v: number) => (ends.some((d) => gap(d, spot(v)) < 0.02) ? LOOP_AT + LOOP_R + 0.08 : CORNER); // the loop hangs clear of the last hook
    /** Beside a device that hangs there, its loop needs the room: the hook moves on. */
    const aside = (v: number) => {
      const d = ends.find((e) => gap(e, spot(v)) < LOOP_AT + LOOP_R), mid = d && (l.alongX ? d.x : d.z), off = d && Math.abs((l.alongX ? d.z : d.x) - l.at);
      return mid === undefined ? v : mid + (v < mid ? -1 : 1) * Math.sqrt((LOOP_AT + LOOP_R) ** 2 - off! ** 2);
    };
    const marks = l.legs.flat().flatMap((v) => [v - clear(v), v + clear(v)]).concat(hi - lo < 0.45 ? (lo + hi) / 2 : []).map(aside).filter((v) => v > lo + 0.05 && v < hi - 0.05).sort((a, b) => a - b);
    const at: number[] = [];
    for (const v of marks) if (!at.length || v - at[at.length - 1]! > 0.35) at.push(v);
    // an end whose hook had to go still gets one: no stretch hangs unheld
    if ((at[0] ?? hi) - lo > HOOK_SPAN) at.unshift(lo + CORNER);
    if (hi - at[at.length - 1]! > HOOK_SPAN) at.push(hi - CORNER);
    const filled = at.flatMap((v, i) => {
      if (!i) return [v];
      const from = at[i - 1]!, n = Math.ceil((v - from) / HOOK_SPAN - 1e-9);
      return Array.from({ length: n }, (_, k) => from + ((v - from) * (k + 1)) / n);
    });
    for (const v of filled) {
      const cables = l.legs.filter(([a, b]) => v >= a && v <= b).length;
      hooks.push({ ...spot(v), alongX: l.alongX, cables, size: size(cables) });
    }
  }
  return { ways, hooks, risers: best.picked.map((p) => p.riser), metres: metresOf(middle) };
}

/** One full turn to the right that sinks a little: starts and ends level, the way the cable runs. */
export class SpareLoop extends THREE.Curve<THREE.Vector3> {
  constructor(private from: THREE.Vector3, private along: THREE.Vector3, private r: number, private drop: number) { super(); }
  override getPoint(t: number, target = new THREE.Vector3()) {
    const a = t * Math.PI * 2, s = this.r * Math.sin(a), c = this.r * (1 - Math.cos(a));
    return target.set(this.from.x + this.along.x * s - this.along.z * c, this.from.y - this.drop * t * t * (3 - 2 * t), this.from.z + this.along.z * s + this.along.x * c);
  }
}
