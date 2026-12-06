/** Pure edge helpers: routing mode, parallel-link bends, serial zig-zag, label level-of-detail. */

/** Straight centre-to-centre links (Packet Tracer logical view) or a gentle bow on every link. */
export type EdgeRouting = 'straight' | 'curve';
export const DEFAULT_EDGE_ROUTING: EdgeRouting = 'straight';
/** Below this zoom, port labels hide so dense topologies stay clean. */
export const EDGE_DETAIL_MIN_ZOOM = 0.7;
/** Sideways spacing between parallel links, and the bow of a single link in curve mode. */
export const PARALLEL_GAP = 26;
export const CURVE_BOW = 18;

export const showEdgeDetail = (zoom: number) => zoom >= EDGE_DETAIL_MIN_ZOOM;

/**
 * Bend per link id: links sharing the same two nodes fan out symmetrically.
 * The sign follows a canonical node order so A->B and B->A links bow apart, not onto each other.
 */
export function parallelBends(links: { id: string; source: string; target: string }[], mode: EdgeRouting): Map<string, number> {
  const groups = new Map<string, { id: string; flip: boolean }[]>();
  for (const l of links) {
    const flip = l.source > l.target;
    const key = flip ? `${l.target}|${l.source}` : `${l.source}|${l.target}`;
    groups.set(key, [...(groups.get(key) ?? []), { id: l.id, flip }]);
  }
  const out = new Map<string, number>();
  const base = mode === 'curve' ? CURVE_BOW : 0;
  for (const g of groups.values()) {
    g.forEach((l, i) => {
      const b = base + (i - (g.length - 1) / 2) * PARALLEL_GAP;
      out.set(l.id, l.flip ? -b : b);
    });
  }
  return out;
}

/**
 * Straight single links that would run through another node's icon or caption get a bow clear of every one of them
 * (RC7 M21, RC9 M21). `centers` = icon centres in flow coords ('id#cap' = that node's caption box). Links already bent
 * (parallel groups, curve mode) are left alone. The bowed curve is sampled against ALL obstacles, so clearing one never
 * lands the cable on a third node; if no bow up to the cap is clear, the least-bad one is kept.
 */
export function avoidNodes(
  links: { id: string; source: string; target: string }[],
  centers: Map<string, { x: number; y: number }>,
  bends: Map<string, number>,
  radius = 56,
): Map<string, number> {
  const out = new Map(bends);
  const obstacles = Array.from(centers, ([id, c]) => ({ owner: id.split('#')[0], x: c.x, y: c.y }));
  // The widest bow tried below (160) moves the curve midpoint 160 px off the chord: nothing farther can matter.
  const reach = 160 + radius;
  for (const l of links) {
    const a = centers.get(l.source), b = centers.get(l.target);
    if (!a || !b || out.get(l.id)) continue;
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < 1) continue;
    const nx = (b.x - a.x) / len, ny = (b.y - a.y) / len;
    // Only obstacles near this link's box: O(links x nodes) hypot sampling took ~0.6 s on 200 nodes (RC23 T-03).
    const x0 = Math.min(a.x, b.x) - reach, x1 = Math.max(a.x, b.x) + reach, y0 = Math.min(a.y, b.y) - reach, y1 = Math.max(a.y, b.y) + reach;
    const others = obstacles.filter((o) => o.owner !== l.source && o.owner !== l.target && o.x >= x0 && o.x <= x1 && o.y >= y0 && o.y <= y1);
    // Smallest distance from the bowed curve (midpoint offset `bend` along (-ny, nx), 4t(1-t) profile) to any obstacle centre.
    const gap = (bend: number) => {
      let m = Infinity;
      for (let i = 1; i < 24; i++) {
        const t = i / 24, off = bend * 4 * t * (1 - t);
        const px = a.x + (b.x - a.x) * t - ny * off, py = a.y + (b.y - a.y) * t + nx * off;
        for (const c of others) m = Math.min(m, Math.hypot(c.x - px, c.y - py));
      }
      return m;
    };
    if (gap(0) >= radius) continue;
    // Away from the obstacle nearest the chord first, then the other side.
    let near = 0, nearD = Infinity;
    for (const c of others) {
      const d = (c.y - a.y) * nx - (c.x - a.x) * ny;
      if (Math.abs(d) < nearD) { nearD = Math.abs(d); near = d; }
    }
    const sign = near > 0 ? -1 : 1;
    let best = 0, bestGap = gap(0);
    search: for (const k of [30, 45, 60, 80, 100, 130, 160]) {
      for (const bend of [sign * k, -sign * k]) {
        const g = gap(bend);
        if (g > bestGap) { best = bend; bestGap = g; }
        if (g >= radius) { best = bend; break search; }
      }
    }
    if (best) out.set(l.id, best);
  }
  return out;
}

/** Lightning-style serial cable: straight run with alternating offsets. */
export function zigzagPath(sx: number, sy: number, tx: number, ty: number, amp = 4, step = 10): string {
  const len = Math.hypot(tx - sx, ty - sy);
  const n = Math.max(2, Math.round(len / step));
  const nx = len ? -(ty - sy) / len : 0;
  const ny = len ? (tx - sx) / len : 0;
  let d = `M${sx},${sy}`;
  for (let i = 1; i < n; i++) {
    const s = i % 2 ? amp : -amp;
    d += ` L${sx + ((tx - sx) * i) / n + nx * s},${sy + ((ty - sy) * i) / n + ny * s}`;
  }
  return `${d} L${tx},${ty}`;
}

const PORT_ABBR: [RegExp, string][] = [
  [/^HundredGig(?:abit)?E(?:thernet)?/i, 'Hu'],
  [/^FortyGig(?:abit)?E(?:thernet)?/i, 'Fo'],
  [/^TwentyFiveGig(?:abit)?E(?:thernet)?/i, 'Twe'],
  [/^TwoPointFiveGig(?:abit)?E(?:thernet)?/i, 'Tw'],
  [/^FiveGig(?:abit)?E(?:thernet)?/i, 'Fi'],
  [/^TenGig(?:abit)?E(?:thernet)?/i, 'Te'],
  [/^GigabitEthernet/i, 'Gi'],
  [/^FastEthernet/i, 'Fa'],
  [/^Ethernet/i, 'Eth'],
  [/^Serial/i, 'Se'],
];

/** Short port name for canvas labels, IOS show-style ("GigabitEthernet1/0/2" -> "Gi1/0/2"). */
export function shortPort(name: string): string {
  for (const [re, abbr] of PORT_ABBR) if (re.test(name)) return name.replace(re, abbr);
  return name;
}
