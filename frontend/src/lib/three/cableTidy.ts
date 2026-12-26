import * as THREE from 'three';

/** How a data cable is laid: `auto` = the tidy algorithm, `left`/`right` = strapped to that rack post (seen from the front), `loose` = not strapped. */
export type CableDressing = 'auto' | 'left' | 'right' | 'loose';

/**
 * Lengths a pre-terminated cable is sold in, metres. Cat6A: Panduit TX6A-SD (0.5-10 m by 0.5, to 20 m by 1, to 60 m by 5). DAC/AOC: Cisco c78-455693 and c78-736282. LC fibre: Ubiquiti
 * and Corning jumpers. MPO: only 5 m is confirmed, the rest are common sizes. Coax and DC leads are cut to length on site.
 */
const FIBRE = [0.5, 1, 2, 3, 5, 10, 15, 20, 30];
const COPPER = [...Array.from({ length: 20 }, (_, i) => (i + 1) / 2), ...Array.from({ length: 10 }, (_, i) => 11 + i), ...Array.from({ length: 8 }, (_, i) => 25 + i * 5)];
export const STOCK_BY_MEDIA: Record<string, readonly number[]> = {
  cat6a: COPPER, cat6a_xc: COPPER, cat6a_oob: COPPER, os2: FIBRE, os2apc: FIBRE, om3: FIBRE, om4: FIBRE, om5: FIBRE,
  mpo: [1, 3, 5, 7, 10, 15, 20, 30], dac: [1, 1.5, 2, 2.5, 3, 5, 7, 10], aoc: [1, 2, 3, 5, 7, 10, 15, 20, 25, 30],
};

/** Shortest length on sale that reaches; undefined for cable cut on site or a run longer than any stock size. */
export const stockFor = (media: string, routeM: number) => STOCK_BY_MEDIA[media]?.find((s) => s >= routeM * 1.01);

/** Twisted pair a technician can cut from the reel and crimp; everything else comes with its ends on. */
const CRIMPED = /^cat/;
/** The cable for a route: a factory cord, or one crimped on site when the route is shorter than the shortest cord needs or the next
 *  cord would leave more than a metre over. `own` is a length somebody chose: not one on sale means it was made on site too. */
export function lengthFor(media: string, routeM: number, own?: number): { m: number | undefined; onSite: boolean } {
  const cord = stockFor(media, routeM), crimp = CRIMPED.test(media);
  if (own !== undefined) return { m: own, onSite: crimp && !STOCK_BY_MEDIA[media]?.includes(own) };
  if (!crimp || (cord !== undefined && routeM >= 0.35 && cord - routeM <= 1.01)) return { m: cord, onSite: false };
  return { m: Math.ceil((routeM * 1.03 + 0.03) * 20) / 20, onSite: true };
}

/**
 * Which side post each run of one rack is strapped to. Up to one full bundle everything goes to `prefer` (the side most ports are
 * on), which leaves the other post to the power leads. Beyond that the runs are split so that total cable length plus a price per
 * opened bundle is minimal: sorted by how much shorter the left side is, some prefix goes left, and trying every prefix is exact.
 */
export function splitSides(runs: readonly { id: number; left: number; right: number }[], prefer: 1 | -1, max = 24, bundlePrice = 1): Map<number, 1 | -1> {
  const n = runs.length;
  if (n <= max) return new Map(runs.map((r) => [r.id, prefer]));
  const order = [...runs].sort((a, b) => a.left - a.right - (b.left - b.right) || a.id - b.id);
  let sum = order.reduce((s, r) => s + r.right, 0), best = Infinity, cut = 0;
  for (let k = 0; k <= n; k++) {
    const cost = sum + bundlePrice * (Math.ceil(k / max) + Math.ceil((n - k) / max));
    if (cost < best - 1e-9) { best = cost; cut = k; }
    if (k < n) sum += order[k]!.left - order[k]!.right;
  }
  return new Map(order.map((r, k) => [r.id, k < cut ? -1 : 1]));
}

export interface CoilSpec { turns: number; radiusM: number; usedM: number }

/** Spare cable as whole turns: as few as fit a hand-sized coil, never tighter than the cable may bend. Null when it is too short to coil. */
export function coilSpec(spareM: number, minBendM: number, cableR: number, minCoilDiameterM = 0, largest = 0.085): CoilSpec | null {
  const low = Math.max(0.04, minBendM * 1.15, cableR * 8, minCoilDiameterM / 2), high = Math.max(low, largest);
  let turns = Math.ceil(spareM / (2 * Math.PI * high)), radiusM = spareM / (2 * Math.PI * turns);
  if (spareM <= 0) return null;
  if (radiusM < low) { turns -= 1; radiusM = high; }
  return turns < 1 ? null : { turns, radiusM, usedM: turns * 2 * Math.PI * radiusM };
}

/** Centreline of a coil whose turns lie packed in a round bundle. `top` is the direction from the centre to where it is held. */
export function coilCurve(centre: THREE.Vector3, normal: THREE.Vector3, top: THREE.Vector3, spec: CoilSpec, cableR: number): THREE.CatmullRomCurve3 {
  const side = new THREE.Vector3().crossVectors(normal, top).normalize(), pitch = cableR * 2.1, spots: [number, number][] = [];
  for (let j = -4; j <= 4; j++) for (let k = -4; k <= 4; k++) spots.push([(k + (j & 1) / 2) * pitch, j * pitch * 0.866]);
  spots.sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
  const pts: THREE.Vector3[] = [], per = 26;
  for (let i = 0; i <= spec.turns * per; i++) {
    const t = i / per, k = Math.floor(t), f = THREE.MathUtils.smoothstep(t - k, 0.6, 1), p = spots[k % spots.length]!, q = spots[(k + 1) % spots.length]!;
    const a = t * 2 * Math.PI, r = spec.radiusM + p[0] + (q[0] - p[0]) * f, off = p[1] + (q[1] - p[1]) * f;
    pts.push(centre.clone().addScaledVector(top, Math.cos(a) * r).addScaledVector(side, Math.sin(a) * r).addScaledVector(normal, off));
  }
  return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
}

/** Half thickness of the packed turns. */
export const coilThickness = (spec: CoilSpec, cableR: number) => cableR * (1 + 2.1 * Math.min(4, Math.sqrt(spec.turns / 3)));
