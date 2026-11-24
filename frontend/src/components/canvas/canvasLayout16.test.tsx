import { renderToStaticMarkup } from 'react-dom/server';
import { ReactFlowProvider } from '@xyflow/react';
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import type { LinkModel, NodeKind, NodeModel } from '@/api/types';
import { DeviceNode } from './DeviceNode';
import { vendorBadge } from '@/components/icons/NetworkDeviceIcon';
import { hierarchyLayout } from './hierarchyLayout';

const N = (id: string, kind: NodeKind) => ({ id, name: id, kind, interfaces: [{ id: `${id}:i` }] }) as unknown as NodeModel;
// RC3 screenshot: 16 nodes, one fiber link, everything else unlinked.
const kinds: NodeKind[] = ['host', 'server', 'router', 'router', 'switch', 'switch', 'switch', 'firewall', 'firewall', 'firewall', 'firewall', 'server', 'host', 'host', 'ap', 'cpe'];
const nodes = kinds.map((k, i) => N(`n${i}`, k));
const links = [{ id: 'l', a_iface: 'n2:i', b_iface: 'n4:i' }] as unknown as LinkModel[];
const W = 144, H = 120; // DeviceNode box: 72px icon disc + name + kind/IP caption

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
  it('canvas sources: no uppercase/mono text, handles hidden outside Link mode, no native tooltips', () => {
    for (const f of ['DeviceNode.tsx', 'PulseEdge.tsx', 'OverlayChips.tsx', 'LinkLabels.tsx']) {
      const src = readFileSync(`src/components/canvas/${f}`, 'utf8');
      expect(src).not.toMatch(/uppercase|font-mono|text-transform/);
    }
    const node = readFileSync('src/components/canvas/DeviceNode.tsx', 'utf8');
    expect(node).toContain('className="ng-port-handle"');
    expect(readFileSync('src/App.tsx', 'utf8')).toContain('<TooltipLayer />'); // native title tooltips paint as a black box in the desktop webview; the layer themes them
    expect(readFileSync('src/components/canvas/PulseEdge.tsx', 'utf8')).not.toContain('<title>{data');
    const css = readFileSync('src/theme/globals.css', 'utf8');
    expect(css).toMatch(/\.react-flow__handle\.ng-port-handle \{\s*opacity: 0;/);
    expect(css).toMatch(/\.ng-link-mode \.react-flow__node:hover \.react-flow__handle\.ng-port-handle/);
  });
  it('rendered captions: name only; singular sentence-case kind lives in the tooltip, whatever the pack data casing', () => {
    const cases: [string, string][] = [['ROUTERS:ccr2116', 'Router'], ['SWITCHES:crs326', 'Switch'], ['FIREWALLS:pa3410', 'Firewall'], ['POWER:ups', 'Power']];
    for (const [dt, want] of cases) {
      const html = renderToStaticMarkup(<ReactFlowProvider><DeviceNode {...({ id: 'x', selected: false, data: { name: 'n', kind: 'router', nos: 'frr', mode: 'sim', status: 'running', vendorBadge: vendorBadge({ name: 'n', device_type_id: dt }) } } as any)} /></ReactFlowProvider>);
      expect(html).toContain(`title="n — ${want}"`);
      expect(html).not.toContain(`>${want}<`);
      expect(html).not.toContain(want.toUpperCase());
    }
  });
});
