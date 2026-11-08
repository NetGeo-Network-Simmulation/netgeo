import type { SVGProps } from 'react';
import type { NodeKind, NodeModel } from '@/api/types';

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
  | 'rack';

/** Every drawable kind, for tests and the contact sheet. */
export const NETWORK_ICON_KINDS: NetworkIconKind[] = ['router', 'switch-l2', 'switch-l3', 'firewall', 'server', 'olt', 'onu', 'ap', 'ptp-radio', 'desktop', 'laptop', 'cloud', 'modem', 'tower', 'phone', 'rack'];

export function networkIconKind(node: Pick<NodeModel, 'kind' | 'name' | 'device_type_id'>): NetworkIconKind {
  const hint = `${node.name} ${node.device_type_id ?? ''}`.toLowerCase();
  if (node.kind === 'switch') return /(?:l3|layer[ -]?3|core|distribution)/.test(hint) ? 'switch-l3' : 'switch-l2';
  if (node.kind === 'cpe') return /(?:onu|ont)/.test(hint) ? 'onu' : 'ptp-radio';
  if (node.kind === 'ap') return /(?:ptp|radio|bridge|backhaul)/.test(hint) ? 'ptp-radio' : 'ap';
  if (node.kind === 'host') return /laptop|notebook/.test(hint) ? 'laptop' : 'desktop';
  return node.kind as Exclude<NodeKind, 'switch' | 'cpe' | 'ap' | 'host'>;
}

const CATEGORY = new Set(['routers', 'switches', 'firewalls', 'servers', 'hosts', 'olts', 'onus', 'access-points', 'accesspoints', 'cpes']);

/** Caption under the node name: first device_type_id segment in sentence case ("Juniper"); pack categories ("ROUTERS") become the singular ("Router"), whatever the data casing. No device type -> no caption. */
export function vendorBadge(node: Pick<NodeModel, 'name' | 'device_type_id'>): string {
  const w = (node.device_type_id?.split(':', 1)[0] ?? '').replace(/[^a-z0-9]/gi, '').toLowerCase();
  const one = CATEGORY.has(w) ? w.slice(0, w.endsWith('ches') ? -2 : -1) : w;
  return one.charAt(0).toUpperCase() + one.slice(1);
}

// 2.5D hand-drawn icons: oblique top + front (+ side) faces in neutral tokens, fg outline, wobble from a fixed hash
// (stateless, so snapshots are stable and shared vertices stay joined). Original drawings; identity marks are generic notation.
type Pt = [number, number];
type Role = 'top' | 'front' | 'side' | 'line' | 'dot';
type Shape = { d: string; role: Role };

const common = { stroke: 'currentColor', strokeWidth: 1.4, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
const TONE: Record<Exclude<Role, 'line'>, string> = {
  top: 'var(--ng-icon-top, currentColor)',
  front: 'var(--ng-icon-front, currentColor)',
  side: 'var(--ng-icon-side, currentColor)',
  dot: 'currentColor',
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
const poly = (pts: Pt[], close = true): string => {
  const v = pts.map(vtx);
  let d = `M${f(v[0]![0])} ${f(v[0]![1])}`;
  const n = close ? v.length : v.length - 1;
  for (let i = 0; i < n; i++) { const a = v[i]!, b = v[(i + 1) % v.length]!, c = ctl(a, b); d += `Q${f(c[0])} ${f(c[1])} ${f(b[0])} ${f(b[1])}`; }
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
const arrow = (a: Pt, b: Pt, s = 1.6): string => {
  const t = Math.atan2(b[1] - a[1], b[0] - a[0]), h = (k: number): Pt => [b[0] - s * Math.cos(t + k), b[1] - s * Math.sin(t + k)];
  return `${poly([a, b], false)}${poly([h(0.55), b, h(-0.55)], false)}`;
};
const L = (d: string): Shape => ({ d, role: 'line' });
const dot = (x: number, y: number): Shape => ({ d: blob(ring(x, y, 0.7, 0.7, 0, 360, 6)), role: 'dot' });
const box = (x: number, y: number, w: number, h: number, d: number): Shape[] => [
  { d: poly([[x + w, y + d], [x + w + d, y], [x + w + d, y + h], [x + w, y + d + h]]), role: 'side' },
  { d: poly([[x, y + d], [x + w, y + d], [x + w, y + d + h], [x, y + d + h]]), role: 'front' },
  { d: poly([[x, y + d], [x + d, y], [x + w + d, y], [x + w, y + d]]), role: 'top' },
];
const puck = (cx: number, top: number, rx: number, ry: number, h: number): Shape[] => [
  { d: blob([[cx - rx, top], [cx - rx, top + h], ...ring(cx, top + h, rx, ry, 160, 20, 6).slice(0, 6), [cx + rx, top + h], [cx + rx, top]]), role: 'front' },
  { d: blob(ring(cx, top, rx, ry)), role: 'top' },
];

const GLYPHS: Record<NetworkIconKind, Shape[]> = {
  router: [...puck(12, 8.5, 9.5, 4.6, 7), L(arrow([12, 8.5], [6.6, 6.7]) + arrow([12, 8.5], [17.4, 6.7]) + arrow([12, 8.5], [6.6, 10.3]) + arrow([12, 8.5], [17.4, 10.3]))],
  'switch-l2': [...box(2, 6, 17, 10, 4), L(arrow([5, 14.2], [15.5, 14.2]) + arrow([16, 17.6], [5.5, 17.6]))],
  'switch-l3': [...box(2, 6, 17, 10, 4), L(arrow([4.5, 14.2], [10, 14.2], 1.4) + arrow([10.5, 17.6], [5, 17.6], 1.4)), { d: blob(ring(14.8, 16, 2.8, 2.8, 0, 360, 8)), role: 'top' }, L(poly([[14.8, 13.9], [14.8, 18.1]], false) + poly([[12.7, 16], [16.9, 16]], false))],
  firewall: [...box(2, 4, 17, 15, 4), L(poly([[2, 13], [19, 13]], false) + poly([[2, 18], [19, 18]], false) + poly([[10, 8], [10, 13]], false) + poly([[6, 13], [6, 18]], false) + poly([[14, 13], [14, 18]], false) + poly([[10, 18], [10, 23]], false))],
  server: [...box(4, 2, 12, 17, 4), L(poly([[4, 12], [16, 12]], false) + poly([[4, 17.5], [16, 17.5]], false) + poly([[9, 8.8], [14, 8.8]], false) + poly([[9, 14.8], [14, 14.8]], false) + poly([[9, 20.3], [14, 20.3]], false)), dot(6.4, 8.8), dot(6.4, 14.8), dot(6.4, 20.3)],
  olt: [...box(2, 5, 17, 12, 4), L(poly([[2, 13], [19, 13]], false) + poly([[2, 17], [19, 17]], false)), dot(4.6, 11.1), dot(7.4, 11.1), dot(4.6, 15), dot(7.4, 15), dot(4.6, 19), dot(7.4, 19)],
  onu: [...box(3, 9, 14, 8, 4), L(poly([[6, 9.6], [5, 3]], false) + poly([[14, 9.6], [15, 3]], false)), dot(6, 17), dot(8.8, 17), L(poly([[12, 17], [15, 17]], false))],
  ap: [...puck(12, 16, 9.5, 3.5, 2.6), L(poly([[8, 12.4], [12, 10.6], [16, 12.4]], false).replace(/L/g, 'L') + poly([[4.8, 9.4], [12, 5.2], [19.2, 9.4]], false))],
  'ptp-radio': [{ d: blob(ring(10, 9.5, 7.2, 7.2)), role: 'front' }, { d: blob(ring(9.2, 9, 5.2, 5.2)), role: 'top' }, L(poly([[9.2, 9], [14.5, 4.5]], false) + poly([[10, 16.8], [10, 21]], false) + poly([[6, 21.5], [14, 21.5]], false) + poly([[16.5, 11], [19, 9], [20.5, 6.5]], false)), dot(9.2, 9)],
  desktop: [...box(2, 3, 17, 11, 3), { d: poly([[4.2, 7.5], [16.8, 7.5], [16.8, 15.5], [4.2, 15.5]]), role: 'top' }, { d: poly([[9, 17], [13, 17], [14, 20], [8, 20]]), role: 'front' }, { d: blob(ring(11, 21, 6.5, 1.5, 0, 360, 8)), role: 'top' }],
  laptop: [{ d: poly([[5, 3], [19, 3], [20, 13], [4, 13]]), role: 'front' }, { d: poly([[6.6, 5], [17.4, 5], [18.1, 11.4], [5.9, 11.4]]), role: 'top' }, { d: poly([[4, 13], [20, 13], [23, 18.5], [1, 18.5]]), role: 'top' }, { d: poly([[1, 18.5], [23, 18.5], [23, 21], [1, 21]]), role: 'front' }, L(poly([[9, 16], [15, 16]], false))],
  cloud: [{ d: blob([[4, 20.4], [2.4, 16.5], [5, 13], [9, 12], [11, 8], [16, 7.6], [18.6, 11], [21.8, 12.8], [22.4, 17.4], [19.6, 20.4]]), role: 'front' }, { d: blob([[4, 18.8], [2.4, 15], [5, 11.5], [9, 10.5], [11, 6.5], [16, 6], [18.6, 9.5], [21.8, 11.3], [22.2, 15.6], [19.6, 18.8]]), role: 'top' }],
  modem: [...box(2, 11, 17, 5, 4), L(poly([[6, 12], [4.6, 3.5]], false) + poly([[15, 12], [16.4, 3.5]], false)), dot(5, 18.6), dot(8, 18.6), dot(11, 18.6), L(poly([[14, 18.6], [17, 18.6]], false))],
  tower: [{ d: poly([[12, 3], [12, 22], [19, 20]]), role: 'side' }, { d: poly([[12, 3], [5, 20], [12, 22]]), role: 'front' }, L(poly([[7.4, 14.6], [12, 16.6]], false) + poly([[9.4, 9.4], [12, 10.4]], false) + poly([[12, 16.6], [16.6, 14.8]], false) + poly([[12, 10.4], [14.6, 9.6]], false) + poly([[8.8, 3.6], [6.4, 5.8]], false) + poly([[15.2, 3.6], [17.6, 5.8]], false)), dot(12, 2.8)],
  phone: [...box(7, 2, 9, 18, 2), { d: poly([[8.6, 6], [14.4, 6], [14.4, 19.2], [8.6, 19.2]]), role: 'top' }, dot(11.5, 21.4)],
  rack: [...box(3, 2, 14, 18, 4), L(poly([[3, 12], [17, 12]], false) + poly([[3, 17], [17, 17]], false) + poly([[6, 9], [14, 9]], false) + poly([[6, 14.5], [14, 14.5]], false) + poly([[6, 20], [14, 20]], false)), dot(15.4, 9), dot(15.4, 14.5), dot(15.4, 20)],
};

export function NetworkDeviceIcon({ kind, selected, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind; selected?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} fill="none" {...common} {...(selected ? { stroke: 'var(--ng-primary, currentColor)', 'data-selected': '' } : {})} {...props}>
      {GLYPHS[kind].map((sh, i) => (sh.role === 'line' ? <path key={i} d={sh.d} strokeWidth={1.2} /> : <path key={i} d={sh.d} fill={TONE[sh.role]} strokeWidth={sh.role === 'dot' ? 0.6 : undefined} />))}
    </svg>
  );
}
