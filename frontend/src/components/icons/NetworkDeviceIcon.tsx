import type { SVGProps } from 'react';
import type { NodeModel } from '@/api/types';

export type NetworkIconKind =
  | 'router'
  | 'switch-l2'
  | 'switch-l3'
  | 'firewall'
  | 'server'
  | 'olt'
  | 'onu'
  | 'ap'
  | 'ptp-radio'
  | 'desktop'
  | 'laptop'
  | 'cloud'
  | 'modem'
  | 'tower'
  | 'phone'
  | 'rack'
  | 'power';

/** Every drawable kind, for tests and the contact sheet. */
export const NETWORK_ICON_KINDS: NetworkIconKind[] = ['router', 'switch-l2', 'switch-l3', 'firewall', 'server', 'olt', 'onu', 'ap', 'ptp-radio', 'desktop', 'laptop', 'cloud', 'modem', 'tower', 'phone', 'rack', 'power'];

/** A Map-placed tower is kind 'ap' + intent.map_role 'tower' (RC8 N14). */
const isTower = (node: Pick<NodeModel, 'intent'>) => node.intent?.map_role === 'tower';
/** Kind word for popups and headers: a Map tower is kind 'ap' on the wire but reads "tower" (RC9 N14). */
export const kindLabel = (node: Pick<NodeModel, 'kind' | 'intent'>): string => (isTower(node) ? 'tower' : node.kind);
/** Device type word shared by Inspector, Config Center and Auto-rack: a pack/UPS product reads by its icon ("ups"), not its wire kind "switch" (R19-14). */
export const nodeTypeLabel = (
  node: Pick<NodeModel, 'kind' | 'intent'>,
  deviceType?: { icon?: string | null; builtin?: boolean } | null,
): string => (deviceType?.icon && (!deviceType.builtin || deviceType.icon === 'ups') ? deviceType.icon : kindLabel(node));

export function networkIconKind(node: Pick<NodeModel, 'kind' | 'name' | 'device_type_id'> & Pick<Partial<NodeModel>, 'intent'>): NetworkIconKind {
  if (isTower(node)) return 'tower';
  const hint = `${node.name} ${node.device_type_id ?? ''}`.toLowerCase();
  // Power packs (UPS, PDU, ATS, rectifier) are kind 'switch' on the wire (RC9 R12): the pack id picks the power glyph.
  if (/^power:|^passive:.*pdu/i.test(node.device_type_id ?? '') || (node.kind === 'switch' && /(?:^|[^a-z])(?:ups|pdu)(?:[^a-z]|$)/i.test(node.name))) return 'power';
  if (node.kind === 'switch') return /(?:l3|layer[ -]?3|core|distribution)/.test(hint) ? 'switch-l3' : 'switch-l2';
  if (node.kind === 'cpe') return /(?:onu|ont)/.test(hint) ? 'onu' : 'ptp-radio';
  if (node.kind === 'ap') return /(?:ptp|radio|bridge|backhaul)/.test(hint) ? 'ptp-radio' : 'ap';
  // Pack ONU/ONT devices are kind 'host' (RC6 N05): word-boundary match so "front" does not hit.
  if (node.kind === 'host') return /(?:^|[^a-z])(?:onu|ont)(?:[^a-z]|$)/.test(hint) ? 'onu' : /laptop|notebook/.test(hint) ? 'laptop' : 'desktop';
  // Pack icon keys ("cell-site", "olt-chassis") reach here as kind (RC8 N01): unknown -> generic, never undefined.
  return node.kind in GLYPHS ? (node.kind as NetworkIconKind) : 'switch-l2';
}

// Pack categories whose id segment is not a plural word: shown as the canvas-pt labels ("wireless-ap" used to print "Wirelessap").
const CATEGORY_LABEL: Record<string, string> = { wirelessap: 'Access point', accesspoints: 'Access point', accesspoint: 'Access point', cellsite: 'Cell site', opticaltransport: 'Optical transport', olt: 'OLT', onu: 'ONU', cpe: 'CPE' };
const CATEGORY = new Set(['routers', 'switches', 'firewalls', 'servers', 'hosts', 'olts', 'onus', 'access-points', 'accesspoints', 'cpes']);

/** Caption under the node name: first device_type_id segment in sentence case ("Juniper"); pack categories ("ROUTERS") become the singular ("Router"), whatever the data casing. No device type -> no caption. */
export function vendorBadge(node: Pick<NodeModel, 'name' | 'device_type_id'> & Pick<Partial<NodeModel>, 'intent'>): string {
  if (isTower(node)) return 'Tower';
  const w = (node.device_type_id?.split(':', 1)[0] ?? '').replace(/[^a-z0-9]/gi, '').toLowerCase();
  if (CATEGORY_LABEL[w]) return CATEGORY_LABEL[w];
  const one = CATEGORY.has(w) ? w.slice(0, w.endsWith('ches') ? -2 : -1) : w;
  return one.charAt(0).toUpperCase() + one.slice(1);
}

// NetGeo icon grammar (details: memory-vault/research/design/netgeo-icon-grammar.md)
//  1 one oblique angle (25 deg top face) for every icon      2 ink over colour: outline offset ~1px@48 from the fill
//  3 pencil hatching on the darker side face                 4 softened, irregular corners (deterministic wobble)
//  5 glyphs are hand-lettered strokes, never perfect arrows  Accent is only the selection outline. Original art.
// 2.5D hand-drawn icons: oblique top + front (+ side) faces in neutral tokens, fg outline, wobble from a fixed hash
// (stateless, so snapshots are stable and shared vertices stay joined). Original drawings; identity marks are generic notation.
type Pt = [number, number];
type Role = 'top' | 'front' | 'side' | 'line' | 'glyph' | 'hatch' | 'hi' | 'dot' | 'node';
type Shape = { d: string; role: Role; w?: number };

const common = { stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
const TONE: Record<Exclude<Role, 'line' | 'glyph' | 'hatch' | 'hi'>, string> = {
  top: 'var(--ng-icon-top, currentColor)',
  front: 'var(--ng-icon-front, currentColor)',
  side: 'var(--ng-icon-side, currentColor)',
  dot: 'var(--ng-icon-glyph, currentColor)',
  node: 'currentColor',
};

// integer hash -> [-1, 1]; same inputs always give the same wobble on every engine
const hash = (...n: number[]) => {
  let h = 2166136261;
  for (const v of n) { h = Math.imul(h ^ Math.round(v * 100), 16777619); h ^= h >>> 13; }
  return ((h >>> 0) % 2001) / 1000 - 1;
};
const f = (v: number) => +v.toFixed(2);
const vtx = ([x, y]: Pt): Pt => [x + hash(x, y, 1) * 0.18, y + hash(x, y, 2) * 0.18];
const ctl = (a: Pt, b: Pt): Pt => { // order-independent so shared edges coincide
  const [p, q] = a[0] + a[1] <= b[0] + b[1] ? [a, b] : [b, a];
  return [(a[0] + b[0]) / 2 + hash(p[0], p[1], q[0], q[1], 3) * 0.3, (a[1] + b[1]) / 2 + hash(p[0], p[1], q[0], q[1], 4) * 0.3];
};
const poly = (pts: Pt[], close = true, wob = 0.3): string => {
  const v = pts.map(vtx);
  if (close) { // softened corners: cut each vertex by a slightly different radius and curve through it
    const n = v.length, cut = (p: Pt, q: Pt, r: number): Pt => { const dx = q[0] - p[0], dy = q[1] - p[1], k = Math.min(0.45, r / (Math.hypot(dx, dy) || 1)); return [p[0] + dx * k, p[1] + dy * k]; };
    const a = v.map((p, i) => cut(p, v[(i + n - 1) % n]!, 0.5 + 0.3 * Math.abs(hash(p[0], p[1], 5)))), b = v.map((p, i) => cut(p, v[(i + 1) % n]!, 0.5 + 0.3 * Math.abs(hash(p[0], p[1], 5))));
    let d = `M${f(a[0]![0])} ${f(a[0]![1])}`;
    for (let i = 0; i < n; i++) {
      const p = v[i]!, o = b[i]!, q = a[(i + 1) % n]!, c = ctl(o, q);
      d += `Q${f(p[0])} ${f(p[1])} ${f(o[0])} ${f(o[1])}Q${f(c[0])} ${f(c[1])} ${f(q[0])} ${f(q[1])}`;
    }
    return d;
  }
  let d = `M${f(v[0]![0])} ${f(v[0]![1])}`;
  for (let i = 0; i < v.length - 1; i++) { const a = v[i]!, b = v[i + 1]!, c = ctl(a, b); d += `Q${f(c[0] + (c[0] - (a[0] + b[0]) / 2) * wob)} ${f(c[1] + (c[1] - (a[1] + b[1]) / 2) * wob)} ${f(b[0])} ${f(b[1])}`; }
  return d;
};
const blob = (pts: Pt[]): string => { // closed smooth curve through midpoints
  const v = pts.map(vtx), m = (i: number): Pt => { const a = v[i % v.length]!, b = v[(i + 1) % v.length]!; return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; };
  let d = `M${f(m(0)[0])} ${f(m(0)[1])}`;
  for (let i = 1; i <= v.length; i++) d += `Q${f(v[i % v.length]![0])} ${f(v[i % v.length]![1])} ${f(m(i)[0])} ${f(m(i)[1])}`;
  return d;
};
const ring = (cx: number, cy: number, rx: number, ry: number, from = 0, to = 360, n = 10): Pt[] =>
  Array.from({ length: n }, (_, i) => { const t = ((from + ((to - from) * i) / (to === 360 ? n : n - 1)) * Math.PI) / 180; return [cx + rx * Math.cos(t), cy + ry * Math.sin(t)] as Pt; });
const arrow = (a: Pt, b: Pt, s = 1.6): string => { // hand-lettered: head angle/size vary, shaft bows a little
  const t = Math.atan2(b[1] - a[1], b[0] - a[0]), k = 0.5 + 0.12 * hash(b[0], b[1], 7), z = s * (1 + 0.18 * hash(a[0], a[1], 8));
  const h = (q: number): Pt => [b[0] - z * Math.cos(t + q), b[1] - z * Math.sin(t + q)];
  return `${poly([a, b], false, 1.6)}${poly([h(k), b, h(-k - 0.12)], false)}`;
};
const L = (d: string): Shape => ({ d, role: 'line' }); // structural stroke outside the body (antenna, mast): outline colour
const G = (d: string, w?: number): Shape => ({ d, role: 'glyph', w }); // near-white mark on the body (w: thinner pattern lines)
const dot = (x: number, y: number): Shape => ({ d: blob(ring(x, y, 0.7, 0.7, 0, 360, 6)), role: 'dot' });
const TAN = Math.tan((25 * Math.PI) / 180); // shared oblique angle: depth d runs right d, up d*TAN
const box = (x: number, y0: number, w: number, h: number, d: number): Shape[] => {
  const e = d * TAN, y = y0 + (d - e); // keep the visual top where callers expect it
  const hatch = [0.22, 0.42, 0.62, 0.82].map((t) => poly([[x + w + 0.7, y + e + h * t], [x + w + d - 0.7, y + h * t + 0.3]], false, 0.8)).join('');
  return [
    { d: poly([[x + w, y + e], [x + w + d, y], [x + w + d, y + h], [x + w, y + e + h]]), role: 'side' },
    { d: hatch, role: 'hatch' },
    { d: poly([[x, y + e], [x + w, y + e], [x + w, y + e + h], [x, y + e + h]]), role: 'front' },
    { d: poly([[x, y + e], [x + d, y], [x + w + d, y], [x + w, y + e]]), role: 'top' },
    // light catches the front-top edge: a thin highlight just under it
    { d: poly([[x + 0.9, y + e + 0.65], [x + w - 0.9, y + e + 0.65]], false, 0.6), role: 'hi' },
  ];
};
const puck = (cx: number, top: number, rx: number, ry: number, h: number): Shape[] => [
  { d: blob([[cx - rx, top], [cx - rx, top + h], ...ring(cx, top + h, rx, ry, 160, 20, 6).slice(0, 6), [cx + rx, top + h], [cx + rx, top]]), role: 'front' },
  { d: blob(ring(cx, top, rx, ry)), role: 'top' },
  { d: poly(ring(cx, top + 0.2, rx - 1, ry - 0.9, 30, 150, 7), false, 0.6), role: 'hi' },
];

const GLYPHS: Record<NetworkIconKind, Shape[]> = {
  router: [...puck(12, 8.5, 9.5, 4.6, 7), G(arrow([12, 8.5], [6.6, 6.7]) + arrow([12, 8.5], [17.4, 6.7]) + arrow([12, 8.5], [6.6, 10.3]) + arrow([12, 8.5], [17.4, 10.3]))],
  'switch-l2': [...box(2, 6, 17, 10, 4), G(arrow([5, 14.2], [15.5, 14.2]) + arrow([16, 17.6], [5.5, 17.6]))],
  'switch-l3': [...box(2, 6, 17, 10, 4), G(arrow([4.5, 14.2], [10, 14.2], 1.4) + arrow([10.5, 17.6], [5, 17.6], 1.4)), { d: blob(ring(14.8, 16, 2.8, 2.8, 0, 360, 8)), role: 'top' }, G(poly([[14.8, 13.9], [14.8, 18.1]], false) + poly([[12.7, 16], [16.9, 16]], false))],
  firewall: [...box(2, 4, 17, 15, 4), G(poly([[2, 13], [19, 13]], false) + poly([[2, 18], [19, 18]], false) + poly([[10, 8], [10, 13]], false) + poly([[6, 13], [6, 18]], false) + poly([[14, 13], [14, 18]], false) + poly([[10, 18], [10, 23]], false), 1.1)],
  server: [...box(4, 2, 12, 17, 4), G(poly([[4, 12], [16, 12]], false) + poly([[4, 17.5], [16, 17.5]], false) + poly([[9, 8.8], [14, 8.8]], false) + poly([[9, 14.8], [14, 14.8]], false) + poly([[9, 20.3], [14, 20.3]], false)), dot(6.4, 8.8), dot(6.4, 14.8), dot(6.4, 20.3)],
  olt: [...box(2, 5, 17, 12, 4), G(poly([[2, 13], [19, 13]], false) + poly([[2, 17], [19, 17]], false)), dot(4.6, 11.1), dot(7.4, 11.1), dot(4.6, 15), dot(7.4, 15), dot(4.6, 19), dot(7.4, 19)],
  onu: [...box(3, 9, 14, 8, 4), L(poly([[6, 9.6], [5, 3]], false) + poly([[14, 9.6], [15, 3]], false)), dot(6, 17), dot(8.8, 17), G(poly([[12, 17], [15, 17]], false))],
  ap: [...box(2, 8, 17, 7, 5), G(poly([[6, 17.5], [8.5, 15.2], [11, 17.5], [13.5, 15.2], [16, 17.5]], false) + poly([[6, 20.5], [8.5, 18.6], [11, 20.5], [13.5, 18.6], [16, 20.5]], false))],
  'ptp-radio': [{ d: blob(ring(10, 9.5, 7.2, 7.2)), role: 'front' }, { d: blob(ring(9.2, 9, 5.2, 5.2)), role: 'top' }, G(poly([[9.2, 9], [14.5, 4.5]], false)), L(poly([[10, 16.8], [10, 21]], false) + poly([[6, 21.5], [14, 21.5]], false) + poly([[16.5, 11], [19, 9], [20.5, 6.5]], false)), dot(9.2, 9)],
  desktop: [...box(2, 3, 17, 11, 3), { d: poly([[4.2, 7.5], [16.8, 7.5], [16.8, 15.5], [4.2, 15.5]]), role: 'side' }, { d: poly([[9, 17], [13, 17], [14, 20], [8, 20]]), role: 'front' }, { d: blob(ring(11, 21, 6.5, 1.5, 0, 360, 8)), role: 'top' }],
  laptop: [{ d: poly([[5, 3], [19, 3], [20, 13], [4, 13]]), role: 'front' }, { d: poly([[6.6, 5], [17.4, 5], [18.1, 11.4], [5.9, 11.4]]), role: 'side' }, { d: poly([[4, 13], [20, 13], [23, 18.5], [1, 18.5]]), role: 'top' }, { d: poly([[1, 18.5], [23, 18.5], [23, 21], [1, 21]]), role: 'front' }, G(poly([[9, 16], [15, 16]], false))],
  cloud: [{ d: blob([[4, 20.4], [2.4, 16.5], [5, 13], [9, 12], [11, 8], [16, 7.6], [18.6, 11], [21.8, 12.8], [22.4, 17.4], [19.6, 20.4]]), role: 'front' }, { d: blob([[4, 18.8], [2.4, 15], [5, 11.5], [9, 10.5], [11, 6.5], [16, 6], [18.6, 9.5], [21.8, 11.3], [22.2, 15.6], [19.6, 18.8]]), role: 'top' }],
  modem: [...box(2, 11, 17, 5, 4), L(poly([[6, 12], [4.6, 3.5]], false) + poly([[15, 12], [16.4, 3.5]], false)), dot(5, 18.6), dot(8, 18.6), dot(11, 18.6), G(poly([[14, 18.6], [17, 18.6]], false))],
  tower: [{ d: poly([[12, 3], [12, 22], [19, 20]]), role: 'side' }, { d: poly([[13, 12], [15.6, 16.6]], false, 0.8) + poly([[13, 15.6], [16.8, 18.3]], false, 0.8) + poly([[13, 18.6], [17.4, 19.6]], false, 0.8) + poly([[13, 9], [14.4, 12]], false, 0.8), role: 'hatch' }, { d: poly([[12, 3], [5, 20], [12, 22]]), role: 'front' }, G(poly([[7.4, 14.6], [12, 16.6]], false) + poly([[9.4, 9.4], [12, 10.4]], false) + poly([[12, 16.6], [16.6, 14.8]], false) + poly([[12, 10.4], [14.6, 9.6]], false) ), L(poly([[8.8, 3.6], [6.4, 5.8]], false) + poly([[15.2, 3.6], [17.6, 5.8]], false)), { d: blob(ring(12, 2.8, 0.9, 0.9, 0, 360, 6)), role: 'node' }],
  phone: [...box(7, 2, 9, 18, 2), { d: poly([[8.6, 6], [14.4, 6], [14.4, 19.2], [8.6, 19.2]]), role: 'side' }, dot(11.5, 21.4)],
  power: [...box(3, 3, 14, 17, 4), G(poly([[11.2, 6.4], [7.8, 13.2], [10.8, 13.2], [8.8, 19.4], [13.8, 11.6], [10.8, 11.6], [12.8, 6.4]], false)), dot(15.4, 20)],
  rack: [...box(3, 2, 14, 18, 4), G(poly([[3, 12], [17, 12]], false) + poly([[3, 17], [17, 17]], false) + poly([[6, 9], [14, 9]], false) + poly([[6, 14.5], [14, 14.5]], false) + poly([[6, 20], [14, 20]], false)), dot(15.4, 9), dot(15.4, 14.5), dot(15.4, 20)],
};

/** Drawn art box [x0, y0, x1, y1] in viewBox units (outline offset + stroke included): the canvas ends cables on it. */
// GLYPHS are static: parse each path once, not on every edge render (RC23 T-03: 0.45 s of a 200-node open).
const boundsCache = new Map<NetworkIconKind, [number, number, number, number]>();
export function iconBounds(kind: NetworkIconKind): [number, number, number, number] {
  let b = boundsCache.get(kind);
  if (b) return b;
  const n = GLYPHS[kind].flatMap((s) => s.d.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
  const xs = n.filter((_, i) => i % 2 === 0), ys = n.filter((_, i) => i % 2 === 1);
  b = [Math.min(...xs) - 0.4, Math.min(...ys) - 0.4, Math.max(...xs) + 1.1, Math.max(...ys) + 1.1];
  boundsCache.set(kind, b);
  return b;
}

/**
 * Stroke weights in viewBox units for an icon drawn `size` px wide: the pencil line grows slower than the
 * icon (1.6 px at 24, 2 px at 48, 2.25 px at 60) so big canvas icons stay light and small ones stay legible.
 */
export function iconStrokes(size: number) {
  const u = 24 / size; // viewBox units per screen px
  const outline = +((1.2 + size * 0.0175) * u).toFixed(3);
  return { outline, offset: +(Math.max(0.6, size / 48) * u).toFixed(3), hatch: size >= 30, u };
}

export function NetworkDeviceIcon({ kind, selected, size = 48, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind; selected?: boolean; size?: number }) {
  const k = iconStrokes(size);
  const nudge = `translate(${k.offset} ${k.offset})`;
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} fill="none" shapeRendering="geometricPrecision" {...common} strokeWidth={k.outline} {...(selected ? { stroke: 'var(--ng-primary, currentColor)', 'data-selected': '' } : {})} {...props}>
      {GLYPHS[kind].map((sh, i) => {
        if (sh.role === 'dot' || sh.role === 'node') return <path key={i} d={sh.d} fill={TONE[sh.role]} stroke="none" />;
        if (sh.role === 'glyph') return <path key={i} d={sh.d} stroke="var(--ng-icon-glyph, currentColor)" strokeWidth={+((k.outline * (sh.w ?? 1.5)) / 1.5).toFixed(3)} />;
        if (sh.role === 'hatch') return k.hatch ? <path key={i} d={sh.d} strokeWidth={+(k.outline * 0.5).toFixed(3)} strokeOpacity={0.5} transform={nudge} data-hatch="" /> : null;
        if (sh.role === 'hi') return <path key={i} d={sh.d} stroke="var(--ng-icon-hi, transparent)" strokeWidth={+(k.outline * 0.55).toFixed(3)} data-hi="" />;
        if (sh.role === 'line') return <path key={i} d={sh.d} strokeWidth={+(k.outline * 0.87).toFixed(3)} />;
        // ink over colour: solid fill, then the pencil outline nudged ~1px off register
        return <g key={i}><path d={sh.d} fill={TONE[sh.role]} stroke="none" /><path d={sh.d} transform={nudge} /></g>;
      })}
    </svg>
  );
}
