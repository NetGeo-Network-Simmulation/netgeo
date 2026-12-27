import * as THREE from 'three';

/**
 * DRAFT cable physics: an inextensible elastic rod under gravity, resting on boxes and a floor.
 *
 *   minimise  sum m/(2 dt^2) |x - y|^2  -  sum m g.x  +  sum (EI / 2h^3) |x[i-1] - 2x[i] + x[i+1]|^2
 *   so that   |x[i+1] - x[i]| = h,  x outside every obstacle,  plugs and straps stay put
 *
 * The bending term is the Euler-Bernoulli energy (EI/2) k^2 per unit length on a chain with spacing h. Each implicit Euler step is
 * solved by ADMM (Overby et al. 2017, "ADMM ⊇ Projective Dynamics"): stretch and contact are projections, everything else is one
 * constant pentadiagonal system, factored once, so a step is O(nodes). It runs while a scene is built, never per frame.
 * Checked in cablePhysics.test.ts against the catenary, the cantilever beam and the heavy elastica.
 *
 * ponytail: no twist, no cable-to-cable contact, no plastic set. Solid copper conductors do keep a bend (they yield at radii well
 * above the installed minimum), so a dressed run is routed, not simulated; only free spans belong here.
 */
export interface CableBody { massPerM: number; /** Bending stiffness, N m^2. */ ei: number; radiusM: number }

export const G = 9.80665; // m/s^2, standard gravity (BIPM)
const E_CU = 117e9, RHO_CU = 8960; // annealed copper
// ponytail: flexible PVC/LSZH ranges over 5-50 MPa with compound and temperature; hang a real cord over a table edge and use
// `eiFromDroop` to replace the estimate.
const E_JACKET = 25e6, RHO_JACKET = 1400, JACKET_FILL = 0.85;

/** Mass and stiffness from the construction. Strands slide on each other, so their stiffnesses add (the free-slip lower bound). */
export function cableBody(odM: number, strands: number, strandM: number, cores = 1): CableBody {
  const area = (Math.PI / 4) * strands * strandM ** 2, i4 = (d: number) => (Math.PI / 64) * d ** 4;
  return {
    massPerM: cores * (RHO_CU * area + RHO_JACKET * Math.max(0, (Math.PI / 4) * odM ** 2 - area) * JACKET_FILL),
    ei: cores * (E_CU * strands * i4(strandM) + E_JACKET * i4(odM)),
    radiusM: (odM / 2) * cores,
  };
}

/** Peirce cantilever test: a cable clamped level at a table edge, `lengthM` free, tip `droopM` lower (small droop: < 0.2 L). */
export const eiFromDroop = (massPerM: number, lengthM: number, droopM: number) => (massPerM * G * lengthM ** 4) / (8 * droopM);

/** Length over which weight wins from stiffness, (EI / w)^(1/3). Shorter free spans hardly sag, longer ones hang. */
export const sagLength = (b: CableBody) => Math.cbrt(b.ei / (b.massPerM * G));

// a 1.7-2.0 mm simplex fibre cord measures 3-5 kgf mm2, 2.9-4.9e-5 N m2 (US 6115522): stiffer than its jacket alone, by the glass and aramid
const FIBRE: CableBody = { ...cableBody(0.002, 0, 0, 2), ei: 2 * 3.9e-5 }, CORD = cableBody(0.0076, 96, 0.0002), DC = cableBody(0.0063, 76, 0.00041), BATT = cableBody(0.009, 190, 0.00041), PATCH = cableBody(0.006, 56, 0.00016), REEL = cableBody(0.0072, 8, 0.00057);
/** Constructions: 26 AWG 7x0.16 patch cord, 23 AWG solid cable from the reel (crimped on site), H05VV-F 3G1.0 cord, 10 mm2 class-5 DC lead, 2 mm duplex fibre, 24 AWG twinax. */
export const CABLE_BODIES: Record<string, CableBody> = {
  os2: FIBRE, os2apc: FIBRE, om3: FIBRE, om4: FIBRE, om5: FIBRE, mpo: cableBody(0.003, 0, 0), aoc: cableBody(0.003, 0, 0),
  cat6a: PATCH, cat6a_xc: PATCH, cat6a_oob: PATCH, cat6a_solid: REEL, cat6a_xc_solid: REEL, cat6a_oob_solid: REEL, dac: cableBody(0.006, 4, 0.00051), coax: cableBody(0.008, 1, 0.0018),
  pwrA: CORD, pwrB: CORD, pwrDC: DC, pwrDCrtn: DC, pwrBatP: BATT, pwrBatN: BATT, pwrPE: cableBody(0.0052, 126, 0.0002),
};

export interface Obstacle { lo: readonly [number, number, number]; hi: readonly [number, number, number] }

export interface CableProblem {
  /** Start shape; it is resampled to `nodes` equal steps. */
  start: readonly THREE.Vector3[];
  /** Real length of the cable between its ends (default: that of `start`). */
  lengthM?: number;
  body: CableBody;
  /** Which nodes are held: the first/last pair of a clamped plug, or a node in a strap or on a tray. */
  held: (index: number, last: number, at: THREE.Vector3) => boolean;
  obstacles?: readonly Obstacle[];
  floorY?: number;
  nodes?: number;
  /** Extra weight tied to one node, such as a coil of spare cable. */
  load?: { node: number; kg: number };
  /** Coulomb friction where it touches something (PVC on painted steel). */
  friction?: number;
}

const resample = (pts: readonly THREE.Vector3[], n: number) => {
  const at = [0];
  for (let i = 1; i < pts.length; i++) at.push(at[i - 1]! + pts[i]!.distanceTo(pts[i - 1]!));
  const total = at[at.length - 1]!, out: THREE.Vector3[] = [];
  for (let k = 0, j = 1; k <= n; k++) {
    const s = (total * k) / n;
    while (j < pts.length - 1 && at[j]! < s) j++;
    out.push(pts[j - 1]!.clone().lerp(pts[j]!, Math.min(1, (s - at[j - 1]!) / Math.max(1e-12, at[j]! - at[j - 1]!))));
  }
  return { out, total };
};

/** One cable; `step()` advances real time, `settle()` runs to rest. */
export class CableSim {
  readonly n: number;
  readonly h: number;
  readonly x: Float64Array;
  private readonly v: Float64Array;
  /** Rest length per step: the drawn distance between two held nodes, an equal share of the rest elsewhere. */
  private readonly rest: Float64Array;
  private readonly edge: Float64Array;
  private readonly du: Float64Array;
  private readonly cu: Float64Array;
  private readonly fixed: Uint8Array;
  private readonly d0: Float64Array;
  private readonly d1: Float64Array;
  private readonly d2: Float64Array;
  private readonly rows: Float64Array[];
  private readonly rho: number;
  private readonly rhoC: number;
  private readonly m: number;

  constructor(private readonly p: CableProblem, private readonly dt = 1 / 60) {
    const n = (this.n = p.nodes ?? 48), { out, total } = resample(p.start, n), size = n + 1;
    const h = (this.h = Math.max(1e-4, (p.lengthM ?? total) / n));
    const arr = () => new Float64Array(size * 3);
    this.x = arr(); this.v = arr(); this.edge = arr(); this.du = arr(); this.cu = arr();
    out.forEach((q, i) => { this.x[i * 3] = q.x; this.x[i * 3 + 1] = q.y; this.x[i * 3 + 2] = q.z; });
    this.fixed = Uint8Array.from(out, (q, i) => (p.held(i, n, q) ? 1 : 0));
    this.rest = new Float64Array(n).fill(-1);
    let taken = 0, loose = n;
    for (let i = 0; i < n; i++) if (this.fixed[i] && this.fixed[i + 1]) { taken += this.rest[i] = out[i]!.distanceTo(out[i + 1]!); loose--; }
    for (let i = 0; i < n; i++) if (this.rest[i]! < 0) this.rest[i] = Math.max(1e-4, h * n - taken) / loose;
    this.m = p.body.massPerM * h;
    const inertia = this.m / (dt * dt), kb = p.body.ei / h ** 3;
    this.rho = 40 * inertia + kb * 0.25;
    this.rhoC = p.obstacles?.length || p.floorY !== undefined ? 20 * inertia : 0;
    // A = inertia + rhoC + kb D'D + rho G'G, bands 0..2
    const a0 = new Float64Array(size).fill(inertia + this.rhoC), a1 = new Float64Array(size), a2 = new Float64Array(size);
    for (let i = 1; i < n; i++) {
      a0[i - 1]! += kb; a0[i]! += 4 * kb; a0[i + 1]! += kb;
      a1[i - 1]! -= 2 * kb; a1[i]! -= 2 * kb; a2[i - 1]! += kb;
    }
    for (let i = 0; i < n; i++) { a0[i]! += this.rho; a0[i + 1]! += this.rho; a1[i]! -= this.rho; }
    this.rows = [a1.slice(), a2.slice()];
    for (let i = 0; i < size; i++) {
      const f = this.fixed;
      if (f[i]) a0[i] = 1;
      if (f[i] || f[i + 1]) a1[i] = 0;
      if (f[i] || f[i + 2]) a2[i] = 0;
    }
    // LDL' of the banded matrix
    this.d0 = new Float64Array(size); this.d1 = new Float64Array(size); this.d2 = new Float64Array(size);
    for (let i = 0; i < size; i++) {
      const l1 = i > 0 ? this.d1[i - 1]! : 0, l2 = i > 1 ? this.d2[i - 2]! : 0;
      const D = a0[i]! - (i > 0 ? l1 * l1 * this.d0[i - 1]! : 0) - (i > 1 ? l2 * l2 * this.d0[i - 2]! : 0);
      this.d0[i] = D;
      this.d1[i] = (a1[i]! - (i > 0 ? l1 * this.d2[i - 1]! * this.d0[i - 1]! : 0)) / D;
      this.d2[i] = a2[i]! / D;
    }
    for (let i = 0; i < n; i++) this.project(i);
  }

  private project(i: number) { // nearest edge vector of length h
    const a = i * 3, { x, edge, du } = this;
    const ex = x[a + 3]! - x[a]! + du[a]!, ey = x[a + 4]! - x[a + 1]! + du[a + 1]!, ez = x[a + 5]! - x[a + 2]! + du[a + 2]!;
    const s = this.rest[i]! / Math.max(1e-12, Math.hypot(ex, ey, ez));
    edge[a] = ex * s; edge[a + 1] = ey * s; edge[a + 2] = ez * s;
  }

  /** Move a point out of the floor and boxes by the shortest way; returns the axis it was pushed along, or -1. */
  private pushOut(q: number[]): number {
    const r = this.p.body.radiusM;
    let axis = -1;
    if (this.p.floorY !== undefined && q[1]! < this.p.floorY + r) { q[1] = this.p.floorY + r; axis = 1; }
    for (const o of this.p.obstacles ?? []) {
      let best = Infinity, bAxis = -1, to = 0;
      for (let k = 0; k < 3; k++) {
        const a = q[k]! - (o.lo[k]! - r), b = o.hi[k]! + r - q[k]!;
        if (a <= 0 || b <= 0) { bAxis = -1; best = -1; break; }
        if (a < best) { best = a; bAxis = k; to = o.lo[k]! - r; }
        if (b < best) { best = b; bAxis = k; to = o.hi[k]! + r; }
      }
      if (best > 0 && bAxis >= 0) { q[bAxis] = to; axis = bAxis; }
    }
    return axis;
  }

  /** Returns the kinetic energy after the step. */
  step(damping = 0.02, iterations = 12): number {
    const { n, x, v, edge, du, cu, fixed, dt, m, rho, rhoC, d0, d1, d2 } = this, size = n + 1, [a1, a2] = this.rows as [Float64Array, Float64Array];
    const old = x.slice(), inertia = m / (dt * dt), y = new Float64Array(size * 3), b = new Float64Array(size);
    const pc = x.slice(), touch = new Int8Array(size).fill(-1), q = [0, 0, 0];
    for (let i = 0; i < size * 3; i++) y[i] = x[i]! + dt * v[i]! * (1 - damping) - (i % 3 === 1 ? G * dt * dt : 0);
    for (let it = 0; it < iterations; it++) {
      for (let k = 0; k < 3; k++) {
        for (let i = 0; i < size; i++) {
          const a = i * 3 + k;
          if (fixed[i]) { b[i] = old[a]!; continue; }
          let r = inertia * y[a]! + rhoC * (pc[a]! - cu[a]!);
          if (k === 1 && this.p.load?.node === i) r -= this.p.load.kg * G;
          if (i > 0) r += rho * (edge[a - 3]! - du[a - 3]!);
          if (i < n) r -= rho * (edge[a]! - du[a]!);
          if (i > 0 && fixed[i - 1]) r -= a1[i - 1]! * old[a - 3]!;
          if (i < n && fixed[i + 1]) r -= a1[i]! * old[a + 3]!;
          if (i > 1 && fixed[i - 2]) r -= a2[i - 2]! * old[a - 6]!;
          if (i < n - 1 && fixed[i + 2]) r -= a2[i]! * old[a + 6]!;
          b[i] = r;
        }
        for (let i = 0; i < size; i++) b[i]! -= (i > 0 ? d1[i - 1]! * b[i - 1]! : 0) + (i > 1 ? d2[i - 2]! * b[i - 2]! : 0);
        for (let i = 0; i < size; i++) b[i]! /= d0[i]!;
        for (let i = size - 1; i >= 0; i--) {
          b[i]! -= (i < n ? d1[i]! * b[i + 1]! : 0) + (i < n - 1 ? d2[i]! * b[i + 2]! : 0);
          x[i * 3 + k] = b[i]!;
        }
      }
      for (let i = 0; i < n; i++) {
        this.project(i);
        for (let a = i * 3; a < i * 3 + 3; a++) du[a]! += x[a + 3]! - x[a]! - edge[a]!;
      }
      if (rhoC) {
        for (let i = 0; i < size; i++) {
          const a = i * 3;
          for (let k = 0; k < 3; k++) q[k] = x[a + k]! + cu[a + k]!;
          touch[i] = this.pushOut(q);
          for (let k = 0; k < 3; k++) { cu[a + k]! += x[a + k]! - q[k]!; pc[a + k] = q[k]!; }
        }
      }
    }
    const mu = this.p.friction ?? 0.4;
    let ke = 0;
    for (let i = 0; i < size; i++) {
      const a = i * 3, ax = touch[i]!;
      if (fixed[i]) { v[a] = v[a + 1] = v[a + 2] = 0; continue; }
      for (let k = 0; k < 3; k++) v[a + k] = (x[a + k]! - old[a + k]!) / dt;
      if (ax >= 0) { // Coulomb: the sideways impulse is at most mu times the contact force the solver found
        const grip = (mu * rhoC * Math.abs(cu[a + ax]!) * dt) / m;
        const s = Math.hypot(ax === 0 ? 0 : v[a]!, ax === 1 ? 0 : v[a + 1]!, ax === 2 ? 0 : v[a + 2]!), keep = s > 0 ? Math.max(0, 1 - grip / s) : 0;
        for (let k = 0; k < 3; k++) if (k !== ax) v[a + k]! *= keep;
      }
      ke += 0.5 * m * (v[a]! ** 2 + v[a + 1]! ** 2 + v[a + 2]! ** 2);
    }
    return ke;
  }

  /** Dynamic relaxation: drop all speed whenever the kinetic energy peaks, until nothing moves. Returns the steps used. */
  settle(maxSteps = 400, speed = 0.002): number {
    const still = 0.5 * this.m * (this.n + 1) * speed * speed;
    let last = 0, quiet = 0;
    for (let s = 1; s <= maxSteps; s++) {
      const ke = this.step(0.01);
      if (ke < last) { this.v.fill(0); last = 0; } else last = ke;
      quiet = ke < still ? quiet + 1 : 0;
      if (quiet > 8) return s;
    }
    return maxSteps;
  }

  points(): THREE.Vector3[] {
    return Array.from({ length: this.n + 1 }, (_, i) => new THREE.Vector3(this.x[i * 3]!, this.x[i * 3 + 1]!, this.x[i * 3 + 2]!));
  }
}

/** Rest shape of a cable that hangs, or lies, where nothing holds it. */
export function settleCable(p: CableProblem, maxSteps?: number): THREE.Vector3[] {
  const sim = new CableSim(p);
  sim.settle(maxSteps);
  return sim.points();
}
