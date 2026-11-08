import { describe, expect, it } from 'vitest';
import type { LinkModel, NodeKind, NodeModel } from '@/api/types';
import { countCrossings, hierarchyLayout } from './hierarchyLayout';
import { legacyHierarchyLayout } from './__fixtures__/legacyHierarchyLayout';

const N = (id: string, kind: NodeKind, name = id) => ({ id, name, kind, interfaces: [{ id: `${id}:i` }] }) as unknown as NodeModel;
const E = (a: string, b: string) => ({ id: `${a}-${b}`, a_iface: `${a}:i`, b_iface: `${b}:i` }) as unknown as LinkModel;
const ids = (p: string, n: number) => Array.from({ length: n }, (_, i) => `${p}${i}`);

function campus() {
  const core = ids('c', 2), dist = ids('d', 4), acc = ids('a', 8), hosts = ids('h', 16);
  const nodes = [N('cloud', 'cloud'), N('fw', 'firewall'), ...core.map((i) => N(i, 'switch', `L3 core ${i}`)), ...dist.map((i) => N(i, 'switch', `L3 dist ${i}`)), ...acc.map((i) => N(i, 'switch')), ...hosts.map((i) => N(i, 'host'))];
  const links = [E('cloud', 'fw'), ...core.map((c) => E('fw', c)), E('c0', 'c1')];
  dist.forEach((d) => core.forEach((c) => links.push(E(c, d))));
  acc.forEach((a, i) => { links.push(E(dist[i % 4]!, a), E(dist[(i + 1) % 4]!, a)); });
  hosts.forEach((h, i) => links.push(E(acc[i % 8]!, h)));
  return { nodes, links };
}
const FIXTURES: Record<string, { nodes: NodeModel[]; links: LinkModel[] }> = {
  ring: { nodes: ids('r', 8).map((i) => N(i, 'router')), links: ids('r', 8).map((r, i, a) => E(r, a[(i + 1) % 8]!)) },
  star: { nodes: [N('s', 'switch'), ...ids('h', 7).map((i) => N(i, 'host'))], links: ids('h', 7).map((h) => E('s', h)) },
  campus: campus(),
  twoComponents: { nodes: [N('r1', 'router'), N('s1', 'switch'), N('h1', 'host'), N('h2', 'host'), N('r2', 'router'), N('s2', 'switch'), N('h3', 'host')], links: [E('r1', 's1'), E('s1', 'h1'), E('s1', 'h2'), E('r2', 's2'), E('s2', 'h3')] },
};
const edgesOf = (links: LinkModel[]): [string, string][] => links.map((l) => [l.a_iface.split(':')[0]!, l.b_iface.split(':')[0]!]);

describe('hierarchyLayout', () => {
  const report: Record<string, [number, number]> = {};
  it.each(Object.keys(FIXTURES))('%s: crossings not worse than legacy; connected nodes closer than unconnected', (name) => {
    const { nodes, links } = FIXTURES[name]!;
    const edges = edgesOf(links);
    const next = hierarchyLayout(nodes, links), old = legacyHierarchyLayout(nodes, links);
    report[name] = [countCrossings(old, edges), countCrossings(next, edges)];
    expect(report[name][1]).toBeLessThanOrEqual(report[name][0]);
    const d = (p: Map<string, { x: number; y: number }>, a: string, b: string) => Math.hypot(p.get(a)!.x - p.get(b)!.x, p.get(a)!.y - p.get(b)!.y);
    const linked = new Set(edges.map(([a, b]) => `${a}|${b}`));
    let cs = 0, cn = 0, us = 0, un = 0;
    const all = nodes.map((n) => n.id) as string[];
    for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) {
      const isL = linked.has(`${all[i]!}|${all[j]!}`) || linked.has(`${all[j]!}|${all[i]!}`);
      if (isL) { cs += d(next, all[i]!, all[j]!); cn++; } else { us += d(next, all[i]!, all[j]!); un++; }
    }
    if (name !== 'star') expect(cs / cn).toBeLessThan(us / un); // star: leaves sit closer to each other than to the hub row
  });
  it('lowers total crossings and puts every node on a unique spot', () => {
    const tot = Object.values(report);
    if (tot.length) expect(tot.reduce((s, r) => s + r[1], 0)).toBeLessThan(tot.reduce((s, r) => s + r[0], 0));
    for (const { nodes, links } of Object.values(FIXTURES)) {
      const p = hierarchyLayout(nodes, links);
      expect(new Set([...p.values()].map((v) => `${v.x},${v.y}`)).size).toBe(nodes.length);
    }
  });
  it('tiers: cloud above router above switch above host; components do not overlap', () => {
    const { nodes, links } = FIXTURES.twoComponents!;
    const p = hierarchyLayout(nodes, links);
    expect(p.get('r1')!.y).toBeLessThan(p.get('s1')!.y);
    expect(p.get('s1')!.y).toBeLessThan(p.get('h1')!.y);
    const c1 = ['r1', 's1', 'h1', 'h2'].map((i) => p.get(i)!.x), c2 = ['r2', 's2', 'h3'].map((i) => p.get(i)!.x);
    expect(Math.max(...c1) < Math.min(...c2) || Math.max(...c2) < Math.min(...c1)).toBe(true);
  });
  it('prints crossings before/after', () => { console.log('CROSSINGS', JSON.stringify(report)); });
});
