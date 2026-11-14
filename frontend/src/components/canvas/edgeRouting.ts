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
