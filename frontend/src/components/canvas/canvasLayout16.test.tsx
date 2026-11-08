import { renderToStaticMarkup } from 'react-dom/server';
import { ReactFlowProvider } from '@xyflow/react';
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import type { LinkModel, NodeKind, NodeModel } from '@/api/types';
import { edgeLabelAnchor } from './edgeRouting';
import { DeviceNode } from './DeviceNode';
import { vendorBadge } from '@/components/icons/NetworkDeviceIcon';
import { hierarchyLayout } from './hierarchyLayout';

const N = (id: string, kind: NodeKind) => ({ id, name: id, kind, interfaces: [{ id: `${id}:i` }] }) as unknown as NodeModel;
// RC3 screenshot: 16 nodes, one fiber link, everything else unlinked.
const kinds: NodeKind[] = ['host', 'server', 'router', 'router', 'switch', 'switch', 'switch', 'firewall', 'firewall', 'firewall', 'firewall', 'server', 'host', 'host', 'ap', 'cpe'];
const nodes = kinds.map((k, i) => N(`n${i}`, k));
const links = [{ id: 'l', a_iface: 'n2:i', b_iface: 'n4:i' }] as unknown as LinkModel[];
const W = 120, H = 100; // DeviceNode box: icon + name + IP caption

describe('canvas RC3 fixture', () => {
  const pos = hierarchyLayout(nodes, links);
  it('no node boxes overlap (so no caption overlaps either)', () => {
    const p = [...pos.values()];
    for (let i = 0; i < p.length; i++) for (let j = i + 1; j < p.length; j++)
      expect(Math.abs(p[i]!.x - p[j]!.x) >= W || Math.abs(p[i]!.y - p[j]!.y) >= H).toBe(true);
  });
  it('unlinked nodes are not a diagonal cascade: they share a grid beside the topology', () => {
    const linkedMaxX = Math.max(pos.get('n2')!.x, pos.get('n4')!.x);
    const loose = nodes.filter((n) => !['n2', 'n4'].includes(n.id)).map((n) => pos.get(n.id)!);
    expect(Math.min(...loose.map((q) => q.x))).toBeGreaterThan(linkedMaxX);
    expect(new Set(loose.map((q) => q.x)).size).toBeLessThanOrEqual(4);
  });
  it('edge label stays off both node boxes, hidden when short or zoomed out', () => {
    const a = pos.get('n2')!, b = pos.get('n4')!;
    const [top, bot] = a.y <= b.y ? [a, b] : [b, a];
    // floating edges attach at the node-box borders
    const [s, t] = [{ x: top.x + W / 2, y: top.y + H }, { x: bot.x + W / 2, y: bot.y }];
    expect(edgeLabelAnchor(s.x, s.y, t.x, t.y, 1, false)).toBeNull(); // too short to clear both captions
    expect(edgeLabelAnchor(0, 0, 60, 0, 1, false)).toBeNull(); // 1 m link
    const l = edgeLabelAnchor(s.x, s.y, t.x, t.y, 1, true)!; // selected: shown, ~100x18 box
    for (const q of [a, b]) {
      const hit = Math.abs(l.x - (q.x + W / 2)) < W / 2 + 50 && Math.abs(l.y - (q.y + H / 2)) < H / 2 + 9;
      expect(hit).toBe(false);
    }
  });
  it('canvas sources: no uppercase/mono text, handles invisible until hover', () => {
    for (const f of ['DeviceNode.tsx', 'PulseEdge.tsx', 'OverlayChips.tsx']) {
      const src = readFileSync(`src/components/canvas/${f}`, 'utf8');
      expect(src).not.toMatch(/uppercase|font-mono|text-transform/);
    }
    expect(readFileSync('src/components/canvas/DeviceNode.tsx', 'utf8')).toMatch(/!opacity-0[^"]*group-hover:!opacity-100/);
  });
  it('rendered captions: singular sentence-case kind, whatever the pack data casing', () => {
    const cases: [string, string][] = [['ROUTERS:ccr2116', 'Router'], ['SWITCHES:crs326', 'Switch'], ['FIREWALLS:pa3410', 'Firewall'], ['POWER:ups', 'Power']];
    for (const [dt, want] of cases) {
      const html = renderToStaticMarkup(<ReactFlowProvider><DeviceNode {...({ id: 'x', selected: false, data: { name: 'n', kind: 'router', nos: 'frr', mode: 'sim', status: 'running', vendorBadge: vendorBadge({ name: 'n', device_type_id: dt }) } } as never)} /></ReactFlowProvider>);
      expect(html).toContain(`>${want}<`);
      expect(html).not.toContain(want.toUpperCase());
    }
  });
});
