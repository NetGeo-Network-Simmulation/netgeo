import * as THREE from 'three';

/**
 * Cables are solid: where two routed or fallen cables would share the same space they are pushed apart until they only touch.
 *
 * Every cable is a chain of short capsules. Position-based contact (Müller et al. 2007) moves each overlapping pair apart, half each.
 * A stiff cable cannot give way at one point only, so the movement spreads some 7 cm to both sides in a smooth bump: one cable lifts
 * over another in a long shallow arc, never in a kink. Plug ends do not move. Runs once while a scene is built.
 *
 * ponytail: friction and weight play no part here, so a pile keeps the order it was laid in.
 */
export interface SolidCable {
  curve: THREE.Curve<THREE.Vector3>;
  radiusM: number;
  /** Tightest bend it may take, metres. */
  minBendM?: number;
  /** Length at each end that keeps its drawn shape (default: plug and boot). */
  holdM?: number;
  /** Already final: others give way to it. */
  fixed?: boolean;
  /** A closed coil: no plug ends to hold. */
  /** A patch cord, which the standard lets bend to 0.7 of its radius where it touches another (cableStandard.ts). */
  soft?: boolean;
  coil?: boolean;
}
/** The box a point of a cable may be moved about in: [x0, y0, z0, x1, y1, z1]; null = nothing solid near it. */
export type Limit = (p: THREE.Vector3, radiusM: number) => readonly number[] | null;

const STEP = 0.008; // capsule length
const HELD = 0.026; // a plug and its boot keep this much of the cable straight
const MOST = 0.035; // a cable gives way by a few diameters; what needs more is not a crossing but two plugs in one socket
const LIMIT = 45000; // capsules; a hall full of racks is seen from too far away to notice a crossing

interface Chain { /** Per node: where it may be moved to. */ walls?: Float64Array; x: Float64Array; from: Float64Array; n: number; r: number; held: Uint8Array; /** 0 at a plug, 1 where the cable can give way freely. */ give: Float64Array; bend: number; /** How far (nodes) a push is passed on: the stiffer the cable, the further. */ half: number; own: Float64Array; moved: boolean; coil: boolean; fixed: boolean }

/** Closest points of segments p-q and u-v, as parameters 0..1. */
function closest(x: Float64Array, p: number, y: Float64Array, u: number, out: { s: number; t: number }) {
  const d1x = x[p + 3]! - x[p]!, d1y = x[p + 4]! - x[p + 1]!, d1z = x[p + 5]! - x[p + 2]!, d2x = y[u + 3]! - y[u]!, d2y = y[u + 4]! - y[u + 1]!, d2z = y[u + 5]! - y[u + 2]!;
  const rx = x[p]! - y[u]!, ry = x[p + 1]! - y[u + 1]!, rz = x[p + 2]! - y[u + 2]!;
  const a = d1x * d1x + d1y * d1y + d1z * d1z + 1e-18, e = d2x * d2x + d2y * d2y + d2z * d2z + 1e-18, f = d2x * rx + d2y * ry + d2z * rz;
  const c = d1x * rx + d1y * ry + d1z * rz, b = d1x * d2x + d1y * d2y + d1z * d2z, den = a * e - b * b;
  let s = den > 1e-9 * a * e ? Math.min(1, Math.max(0, (b * f - c * e) / den)) : 0.5, t = (b * s + f) / e;
  if (t < 0) { t = 0; s = Math.min(1, Math.max(0, -c / a)); } else if (t > 1) { t = 1; s = Math.min(1, Math.max(0, (b - c) / a)); }
  out.s = s; out.t = t;
}

/** Shape of a push along the cable for a reach of `half` nodes. */
const bumps = new Map<number, Float64Array>();
const bump = (half: number) => bumps.get(half) ?? bumps.set(half, Float64Array.from({ length: half + 1 }, (_, d) => 0.5 * (1 + Math.cos((Math.PI * d) / (half + 1))))).get(half)!;
/** Move the cable at (fractional) node `at`, the rest following as its stiffness makes it. */
function yieldTo(c: Chain, at: number, dx: number, dy: number, dz: number) {
  const mid = Math.round(at), HALF = c.half, BUMP = bump(HALF);
  for (let i = Math.max(0, mid - HALF); i <= Math.min(c.n, mid + HALF); i++) {
    const w = BUMP[Math.abs(i - mid)]! * c.give[i]!;
    if (!w) continue;
    const o = i * 3, z = c.from[o + 2]!;
    c.x[o]! += dx * w; c.x[o + 1]! += dy * w; c.x[o + 2]! += dz * w;
    const mx = c.x[o]! - c.from[o]!, my = c.x[o + 1]! - c.from[o + 1]!, mz = c.x[o + 2]! - z, far = Math.hypot(mx, my, mz);
    if (far > MOST) { const f = MOST / far; c.x[o] = c.from[o]! + mx * f; c.x[o + 1] = c.from[o + 1]! + my * f; c.x[o + 2] = z + mz * f; }
    if (c.walls) for (let k = 0; k < 3; k++) c.x[o + k] = Math.min(c.walls[i * 6 + 3 + k]!, Math.max(c.walls[i * 6 + k]!, c.x[o + k]!));
    // racks stand on z = 0: a cable in front of (or behind) the units is never pushed back into them
    else if (!c.coil && Math.abs(z) > 0.2) c.x[o + 2] = z > 0 ? Math.max(c.x[o + 2]!, z - 0.001) : Math.min(c.x[o + 2]!, z + 0.001);
  }
  c.moved = true;
}

/** Evens out the movement along a cable, over a few nodes, plugs untouched. */
function ease(c: Chain, u: Float64Array, rounds: number) {
  for (let k = 0; k < rounds; k++) {
    for (let i = 0; i < (c.n + 1) * 3; i++) u[i] = c.x[i]! - c.from[i]!;
    for (let i = 1; i < c.n; i++) if (!c.held[i]) for (let d = i * 3; d < i * 3 + 3; d++) c.x[d] = c.from[d]! + 0.5 * u[d]! + 0.25 * (u[d - 3]! + u[d + 3]!);
  }
}

/** Where contact has bent a cable tighter than it can take, spread that part of the movement wider. True if there was such a place. */
function unbend(c: Chain, u: Float64Array, rounds: number): boolean {
  let any = false;
  const bendAt = (x: Float64Array, i: number) => { // radius through three nodes two steps apart
    const p = (i - 2) * 3, q = i * 3, v = (i + 2) * 3, ax = x[q]! - x[p]!, ay = x[q + 1]! - x[p + 1]!, az = x[q + 2]! - x[p + 2]!, bx = x[v]! - x[q]!, by = x[v + 1]! - x[q + 1]!, bz = x[v + 2]! - x[q + 2]!;
    const cx = ay * bz - az * by, cy = az * bx - ax * bz, cz = ax * by - ay * bx, area = Math.hypot(cx, cy, cz);
    return (Math.hypot(ax, ay, az) * Math.hypot(bx, by, bz) * Math.hypot(ax + bx, ay + by, az + bz)) / Math.max(1e-12, 2 * area);
  };
  if (!c.bend) return false;
  if (!c.own.length) c.own = Float64Array.from({ length: c.n + 1 }, (_, i) => (i < 2 || i > c.n - 2 ? Infinity : bendAt(c.from, i)));
  for (let m = 0; m < rounds; m++) {
    const soft = new Uint8Array(c.n + 1);
    let found = false;
    for (let i = 2; i < c.n - 1; i++) {
      const now = bendAt(c.x, i);
      if (now >= c.bend * 1.1 || now >= c.own[i]! * 0.995) continue;
      found = any = true;
      for (let j = Math.max(1, i - 12); j <= Math.min(c.n - 1, i + 12); j++) soft[j] = 1;
    }
    if (!found) break;
    for (let k = 0; k < 3; k++) {
      for (let i = 0; i < (c.n + 1) * 3; i++) u[i] = c.x[i]! - c.from[i]!;
      for (let i = 1; i < c.n; i++) if (soft[i] && !c.held[i]) for (let d = i * 3; d < i * 3 + 3; d++) { c.x[d] = c.from[d]! + 0.5 * u[d]! + 0.25 * (u[d - 3]! + u[d + 3]!); if (c.walls) c.x[d] = Math.min(c.walls[i * 6 + 3 + d - i * 3]!, Math.max(c.walls[i * 6 + d - i * 3]!, c.x[d]!)); }
    }
  }
  return any;
}

/** Returns the curves in the same order, new ones where a cable had to give way. */
export function solidCables(cables: readonly SolidCable[], passes = 120, limit?: Limit): THREE.Curve<THREE.Vector3>[] {
  // a scene is rebuilt whenever a model arrives or a device is renamed: cables that did not move keep the answer they had
  const id = passes + '|' + cables.map((c) => [c.radiusM, c.minBendM, c.holdM, c.fixed, c.coil, c.soft, ...Array.from({ length: 17 }, (_, i) => c.curve.getPoint(i / 16).toArray().map((v) => v.toFixed(5)))].join()).join('|');
  const known = answers.get(id);
  if (known) return known;
  const answer = partCables(cables, passes, limit);
  if (answers.size > 24) answers.delete(answers.keys().next().value!);
  answers.set(id, answer);
  return answer;
}
const answers = new Map<string, THREE.Curve<THREE.Vector3>[]>();

function partCables(cables: readonly SolidCable[], passes: number, limit?: Limit): THREE.Curve<THREE.Vector3>[] {
  const same = cables.map((c) => c.curve);
  const lengths = cables.map((c) => c.curve.getLength());
  if (cables.length < 1 || lengths.reduce((s, l) => s + l, 0) / STEP > LIMIT) return same;
  const chains: Chain[] = cables.map((c, k) => {
    const n = Math.max(4, Math.ceil(lengths[k]! / STEP)), x = new Float64Array((n + 1) * 3), pts = c.curve.getSpacedPoints(n), keep = Math.ceil((c.holdM ?? HELD) / (lengths[k]! / n));
    pts.forEach((p, i) => { x[i * 3] = p.x; x[i * 3 + 1] = p.y; x[i * 3 + 2] = p.z; });
    const held = Uint8Array.from({ length: n + 1 }, (_, i) => (c.fixed || (!c.coil && (i <= keep || i >= n - keep)) ? 1 : 0));
    const half = Math.round(8 * THREE.MathUtils.clamp((c.minBendM ?? 0.024) / 0.024, 0.8, 2.2));
    const give = Float64Array.from({ length: n + 1 }, (_, i) => (c.fixed ? 0 : c.coil ? 1 : THREE.MathUtils.smoothstep(Math.min(i, n - i), keep, keep + Math.min(half * 0.7, n / 4))));
    let walls: Float64Array | undefined;
    if (limit && !c.fixed && !c.coil) {
      walls = new Float64Array((n + 1) * 6);
      pts.forEach((p, i) => { const b = limit(p, c.radiusM), at = [p.x, p.y, p.z]; for (let k = 0; k < 3; k++) { walls![i * 6 + k] = Math.min(at[k]!, b ? b[k]! : -99); walls![i * 6 + 3 + k] = Math.max(at[k]!, b ? b[k + 3]! : 99); } });
    }
    return { walls, x, from: x.slice(), n, r: c.radiusM, held, give, own: new Float64Array(0), half, bend: c.coil ? 0 : c.minBendM ?? 0, moved: false, coil: !!c.coil, fixed: !!c.fixed };
  });
  const first: number[] = [];
  let total = 0;
  for (const c of chains) { first.push(total); total += c.n; }
  const owner = new Int32Array(total);
  chains.forEach((c, k) => owner.fill(k, first[k]!, first[k]! + c.n));
  const cell = 2 * Math.max(...chains.map((c) => c.r)) + STEP + 0.003;
  let pairs: number[] = [];
  const a2 = (x: Float64Array, i: number, y: Float64Array, j: number) => ((x[i]! + x[i + 3]! - y[j]! - y[j + 3]!) / 2) ** 2 + ((x[i + 1]! + x[i + 4]! - y[j + 1]! - y[j + 4]!) / 2) ** 2 + ((x[i + 2]! + x[i + 5]! - y[j + 2]! - y[j + 5]!) / 2) ** 2;
  // the list of neighbours reaches 5 mm further than they touch, so it holds until some cable has moved nearly half of that
  const seen = chains.map((c) => new Float64Array(c.x.length));
  const moved = () => chains.some((c, k) => { if (c.fixed) return false; const s = seen[k]!; for (let i = 0; i < s.length; i += 3) if ((c.x[i]! - s[i]!) ** 2 + (c.x[i + 1]! - s[i + 1]!) ** 2 + (c.x[i + 2]! - s[i + 2]!) ** 2 > 0.0023 ** 2) return true; return false; });
  const size = 1 << Math.ceil(Math.log2(Math.max(64, total * 2))), head = new Int32Array(size), tail = new Int32Array(size), next = new Int32Array(total), at3 = new Int32Array(total * 3);
  const bucket = (i: number, j: number, k: number) => (Math.imul(i, 73856093) ^ Math.imul(j, 19349663) ^ Math.imul(k, 83492791)) & (size - 1);
  const near = () => {
    chains.forEach((c, k) => seen[k]!.set(c.x));
    pairs = [];
    // a hash table in flat arrays: every bucket is a chain of capsules in the order they came
    head.fill(-1);
    for (let g = 0; g < total; g++) {
      const c = chains[owner[g]!]!, i = (g - first[owner[g]!]!) * 3;
      const cx = at3[g * 3] = Math.floor((c.x[i]! + c.x[i + 3]!) / 2 / cell), cy = at3[g * 3 + 1] = Math.floor((c.x[i + 1]! + c.x[i + 4]!) / 2 / cell), cz = at3[g * 3 + 2] = Math.floor((c.x[i + 2]! + c.x[i + 5]!) / 2 / cell);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        for (let h = head[bucket(cx + dx, cy + dy, cz + dz)]!; h >= 0; h = next[h]!) {
          if (at3[h * 3] !== cx + dx || at3[h * 3 + 1] !== cy + dy || at3[h * 3 + 2] !== cz + dz) continue;
          const o = chains[owner[h]!]!;
          if (o.fixed && c.fixed) continue;
          if (o === c && (c.coil || g - h < 14)) continue; // neighbours along one cable always touch; a coil is wound without overlap
          const j = (h - first[owner[h]!]!) * 3, far = a2(c.x, i, o.x, j);
          if (far < (Math.hypot(c.r + o.r, STEP) + 0.005) ** 2) pairs.push(h, g);
        }
      }
      const own = bucket(cx, cy, cz);
      next[g] = -1;
      if (head[own]! < 0) head[own] = g; else next[tail[own]!] = g;
      tail[own] = g;
    }
  };
  const at = { s: 0, t: 0 }, u = new Float64Array((Math.max(...chains.map((c) => c.n)) + 1) * 3);
  let walled = chains.some((c) => c.walls);
  for (let pass = 0; pass < passes; pass++) {
    if (!pass || (pass % 3 === 0 && moved())) near();
    let worst = 0;
    for (let q = 0; q < pairs.length; q += 2) {
      const ka = owner[pairs[q]!]!, kb = owner[pairs[q + 1]!]!, a = chains[ka]!, b = chains[kb]!, i = pairs[q]! - first[ka]!, j = pairs[q + 1]! - first[kb]!, p = i * 3, v = j * 3;
      if (a2(a.x, p, b.x, v) > (a.r + b.r) ** 2 + STEP * STEP * 1.2) continue; // the shortest line between two touching pieces is square to both: their middles are no further apart than this
      closest(a.x, p, b.x, v, at);
      const { s, t } = at;
      let dx = a.x[p]! + s * (a.x[p + 3]! - a.x[p]!) - b.x[v]! - t * (b.x[v + 3]! - b.x[v]!);
      let dy = a.x[p + 1]! + s * (a.x[p + 4]! - a.x[p + 1]!) - b.x[v + 1]! - t * (b.x[v + 4]! - b.x[v + 1]!);
      let dz = a.x[p + 2]! + s * (a.x[p + 5]! - a.x[p + 2]!) - b.x[v + 2]! - t * (b.x[v + 5]! - b.x[v + 2]!);
      const dist = Math.hypot(dx, dy, dz), gap = a.r + b.r - dist;
      if (gap <= 1e-5) continue;
      worst = Math.max(worst, gap);
      // which way they part: mostly in depth, one cable passing in front of the other. Up or down is the last resort, because that is
      // where the ports are; when they lie exactly on top of each other the later one goes in front
      let nx = dx, ny = dy * 0.4, nz = dz, nl = Math.hypot(nx, ny, nz);
      if (nl < 2e-4) { nx = 0; ny = 0; nz = ka < kb ? -1 : 1; nl = 1; }
      nx /= nl; ny /= nl; nz /= nl;
      const along = dx * nx + dy * ny + dz * nz, reach = a.r + b.r, need = -along + Math.sqrt(Math.max(0, along * along + reach * reach - dist * dist));
      dx = nx; dy = ny; dz = nz;
      const ga = Math.max(a.give[i]!, a.give[i + 1]!), gb = Math.max(b.give[j]!, b.give[j + 1]!), sum = ga * ga + gb * gb;
      if (sum < 0.02) continue; // two plugs side by side
      const k = Math.min(need, 0.004) / sum;
      yieldTo(a, i + s, dx * k * ga, dy * k * ga, dz * k * ga);
      yieldTo(b, j + t, -dx * k * gb, -dy * k * gb, -dz * k * gb);
    }
    const done = worst < (pass < 60 ? 3e-4 : 1e-3);
    if (walled && (done || pass >= passes - 17)) { // a wall stops a cable dead: ease those corners, a millimetre into the clearance at most, and settle once more
      walled = false;
      for (const c of chains) if (c.walls) { const w = c.walls; c.walls = undefined; if (c.moved) { ease(c, u, 10); unbend(c, u, 20); } c.walls = w.map((v, i) => v + (i % 6 < 3 ? -0.0012 : 0.0012)); }
      continue;
    }
    if (done) break;
    if (pass % 4 === 3) for (const c of chains) if (c.moved) unbend(c, u, 2);
  }
  return chains.map((c, k) => {
    if (!c.moved || c.fixed) return same[k]!;
    if (c.bend >= 0.03 && unbend(c, u, 60) && unbend(c, u, 1)) for (let i = 0; i < c.x.length; i++) c.x[i] = c.from[i]! + (c.x[i]! - c.from[i]!) * 0.5; // twinax and mains cords: the bend limit has the last word, soft patch cords just give way
    if (cables[k]!.soft && c.bend && c.bend < 0.03) { const least = c.bend; c.bend = least * 0.7; for (let k = 0; k < 4 && unbend(c, u, 15); k++); c.bend = least; } // a soft cord gives way where it touches, but not below what it can take
    let far = 0;
    for (let i = 0; i < (c.n + 1) * 3; i++) { u[i] = c.x[i]! - c.from[i]!; far = Math.max(far, Math.abs(u[i]!)); }
    if (far < 1e-4) return same[k]!;
    // the movement goes on top of the drawn curve itself, finely sampled, so every bend it had keeps its exact shape
    const len = lengths[k]!, fine = Math.ceil(len / 0.0025), pts = c.fixed ? [] : cables[k]!.curve.getSpacedPoints(fine);
    pts.forEach((p, i) => {
      const t = (i / fine) * c.n, a = Math.min(c.n - 1, Math.floor(t)), f = t - a, w = (d: number, o: number) => u[Math.min(c.n, Math.max(0, a + o)) * 3 + d]!;
      const move = (d: number) => { // uniform cubic B-spline: continuous curvature
        const g = 1 - f;
        return (g * g * g * w(d, -1) + (3 * f * f * f - 6 * f * f + 4) * w(d, 0) + (-3 * f * f * f + 3 * f * f + 3 * f + 1) * w(d, 1) + f * f * f * w(d, 2)) / 6;
      };
      p.x += move(0); p.y += move(1); p.z += move(2);
    });
    return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
  });
}

/** Deepest overlap between any two of the cables, metres (diagnostics and tests). */
export function deepestOverlap(cables: readonly SolidCable[], skipEnd = 0.04): { depth: number; pair: [number, number] | null } {
  const pts = cables.map((c) => { const len = c.curve.getLength(), n = Math.ceil(len / 0.004); return c.curve.getSpacedPoints(n).filter((_, i) => c.coil || (i * len) / n > skipEnd && ((n - i) * len) / n > skipEnd); });
  let depth = 0, pair: [number, number] | null = null;
  for (let a = 0; a < pts.length; a++) for (let b = a + 1; b < pts.length; b++) {
    const box = new THREE.Box3().setFromPoints(pts[a]!).expandByScalar(0.02);
    const other = pts[b]!.filter((p) => box.containsPoint(p));
    for (const p of pts[a]!) for (const q of other) {
      const d = cables[a]!.radiusM + cables[b]!.radiusM - p.distanceTo(q);
      if (d > depth) { depth = d; pair = [a, b]; }
    }
  }
  return { depth, pair };
}
