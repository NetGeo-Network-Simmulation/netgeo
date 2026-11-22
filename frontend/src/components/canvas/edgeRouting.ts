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
 * Straight single links that would run through another node's icon get a bow clear of it (RC7 M21).
 * `centers` = icon centres in flow coords. Links already bent (parallel groups, curve mode) are left alone.
 * shortcut: one pass, the bowed curve is not re-checked against a third node.
 */
export function avoidNodes(
  links: { id: string; source: string; target: string }[],
  centers: Map<string, { x: number; y: number }>,
  bends: Map<string, number>,
  radius = 56,
): Map<string, number> {
  const out = new Map(bends);
  for (const l of links) {
    const a = centers.get(l.source), b = centers.get(l.target);
    if (!a || !b || out.get(l.id)) continue;
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < 1) continue;
    const nx = (b.x - a.x) / len, ny = (b.y - a.y) / len;
    let best = 0;
    for (const [id, c] of centers) {
      const owner = id.split('#')[0]; // 'n1#cap' is node n1's caption box (RC8 M21)
      if (owner === l.source || owner === l.target) continue;
      const s = ((c.x - a.x) * nx + (c.y - a.y) * ny) / len;
      const d = (c.y - a.y) * nx - (c.x - a.x) * ny; // signed distance along the (-ny, nx) normal
      if (s < 0.05 || s > 0.95 || Math.abs(d) >= radius) continue;
      const need = (radius - Math.abs(d) + 8) / (4 * s * (1 - s));
      if (need > Math.abs(best)) best = d > 0 ? -need : need;
    }
    if (best) out.set(l.id, Math.max(-160, Math.min(160, best)));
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
