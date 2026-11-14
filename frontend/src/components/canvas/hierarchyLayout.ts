/**
 * hierarchyLayout — tiered topology layout, pure and dependency-free.
 * Tiers by role (cloud/WAN -> router/firewall -> L3/OLT -> L2 -> endpoints) on y;
 * order inside a tier by barycenter sweeps (fewest crossings kept); x is placed
 * under the parents' barycenter so endpoints fan below their switch. Connected
 * components are laid side by side with a gap.
 */
import type { LinkModel, NodeModel } from '@/api/types';

const COL_W = 210; // DeviceNode is 144px wide (60px icon + caption); leaves room for port labels
const ROW_H = 160;
const GAP = 1; // empty slots between components
const SWEEPS = 12;
const LOOSE_COLS = 4;

type P = { x: number; y: number };
const L3_HINT = /(?:l3|layer[ -]?3|core|distribution)/i;

function tierOf(n: NodeModel, degree: number, switchNbrs: number): number {
  switch (n.kind) {
    case 'cloud': return 0;
    case 'router': case 'firewall': return 1;
    case 'olt': return 2;
    case 'switch': return L3_HINT.test(n.name) || (degree >= 4 && switchNbrs > 0) ? 2 : 3;
    default: return 4; // ap, cpe, host, server, phone, tower, ...
  }
}

/** Proper segment crossings (shared endpoints excluded); exported for tests. */
export function countCrossings(pos: Map<string, P>, edges: [string, string][]): number {
  const o = (a: P, b: P, c: P) => Math.sign((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x));
  let n = 0;
  for (let i = 0; i < edges.length; i++) for (let j = i + 1; j < edges.length; j++) {
    const [a, b] = edges[i]!; const [c, d] = edges[j]!;
    if (a === c || a === d || b === c || b === d) continue;
    const [A, B, C, D] = [pos.get(a)!, pos.get(b)!, pos.get(c)!, pos.get(d)!];
    if (o(A, B, C) * o(A, B, D) < 0 && o(C, D, A) * o(C, D, B) < 0) n++;
  }
  return n;
}

export function hierarchyLayout(nodes: NodeModel[], links: LinkModel[]): Map<string, P> {
  const ifaceToNode = new Map<string, string>();
  for (const n of nodes) for (const i of n.interfaces) ifaceToNode.set(i.id, n.id);
  const adj = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set<string>()]));
  const edges: [string, string][] = [];
  for (const l of links) {
    const a = ifaceToNode.get(l.a_iface) ?? l.a_iface;
    const b = ifaceToNode.get(l.b_iface) ?? l.b_iface;
    if (a === b || !adj.has(a) || !adj.has(b) || adj.get(a)!.has(b)) continue;
    adj.get(a)!.add(b); adj.get(b)!.add(a); edges.push([a, b]);
  }
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const tier = new Map<string, number>();
  for (const n of nodes) {
    const nb = [...adj.get(n.id)!];
    tier.set(n.id, tierOf(n, nb.length, nb.filter((id) => byId.get(id)!.kind === 'switch').length));
  }

  // Connected components, biggest first, BFS order seeds the initial in-tier order.
  const seen = new Set<string>();
  const comps: string[][] = [];
  for (const n of nodes) {
    if (seen.has(n.id)) continue;
    const comp = [n.id]; seen.add(n.id);
    for (let i = 0; i < comp.length; i++) for (const nb of adj.get(comp[i]!)!) if (!seen.has(nb)) { seen.add(nb); comp.push(nb); }
    comps.push(comp);
  }
  comps.sort((a, b) => b.length - a.length);

  const out = new Map<string, P>();
  let xOff = 0;
  // Unlinked nodes would each become a one-node component and cascade diagonally by tier;
  // they go to a per-kind grid beside the linked topology instead.
  const loose = comps.filter((c) => c.length === 1).map((c) => c[0]!);
  for (const comp of comps.filter((c) => c.length > 1)) {
    const tiers = [...new Set(comp.map((id) => tier.get(id)!))].sort((a, b) => a - b);
    const rows = tiers.map((t) => comp.filter((id) => tier.get(id) === t));
    const rowOf = new Map<string, number>();
    rows.forEach((r, i) => r.forEach((id) => rowOf.set(id, i)));
    const idx = new Map<string, number>();
    const reindex = () => rows.forEach((r) => r.forEach((id, i) => idx.set(id, i)));
    reindex();
    const bary = (id: string, rowsAway: (r: number) => boolean) => {
      const ps = [...adj.get(id)!].filter((nb) => rowsAway(rowOf.get(nb)!)).map((nb) => idx.get(nb)!);
      return ps.length ? ps.reduce((s, v) => s + v, 0) / ps.length : idx.get(id)!;
    };
    const cross = () => {
      const pos = new Map<string, P>();
      rows.forEach((r, y) => r.forEach((id, x) => pos.set(id, { x, y })));
      return countCrossings(pos, edges.filter(([a, b]) => rowOf.has(a) && rowOf.has(b)));
    };
    let best = rows.map((r) => [...r]); let bestC = cross();
    for (let s = 0; s < SWEEPS && bestC > 0; s++) {
      const down = s % 2 === 0;
      const order = down ? rows.map((_, i) => i) : rows.map((_, i) => rows.length - 1 - i);
      for (const ri of order) {
        const key = new Map(rows[ri]!.map((id) => [id, bary(id, (r) => (down ? r < ri : r > ri))]));
        rows[ri]!.sort((a, b) => key.get(a)! - key.get(b)! || idx.get(a)! - idx.get(b)!);
        reindex();
      }
      const c = cross();
      if (c < bestC) { bestC = c; best = rows.map((r) => [...r]); }
    }
    best.forEach((r, i) => { rows[i] = r; }); reindex();

    // x: first row evenly spaced; later rows sit under their upper neighbours, never overlapping.
    const x = new Map<string, number>();
    rows.forEach((r, ri) => {
      let prev = -Infinity;
      r.forEach((id, i) => {
        const up = [...adj.get(id)!].filter((nb) => rowOf.get(nb)! < ri).map((nb) => x.get(nb)!);
        const want = up.length ? up.reduce((s, v) => s + v, 0) / up.length : i * COL_W;
        const v = Math.max(want, prev + COL_W);
        x.set(id, v); prev = v;
      });
    });
    const min = Math.min(...x.values()); const max = Math.max(...x.values());
    for (const id of comp) out.set(id, { x: xOff + (x.get(id)! - min), y: rowOf.get(id)! * ROW_H + 0 });
    xOff += max - min + COL_W * (1 + GAP);
  }
  let y = 0;
  const kinds = [...new Set(loose.map((id) => byId.get(id)!.kind))];
  for (const k of kinds) {
    const g = loose.filter((id) => byId.get(id)!.kind === k);
    const cols = Math.min(LOOSE_COLS, g.length);
    g.forEach((id, i) => out.set(id, { x: xOff + (i % cols) * COL_W, y: y + Math.floor(i / cols) * ROW_H }));
    y += Math.ceil(g.length / cols) * ROW_H;
  }
  return out;
}
