import { describe, expect, it } from 'vitest';
import { avoidNodes, DEFAULT_EDGE_ROUTING, EDGE_DETAIL_MIN_ZOOM, parallelBends, PARALLEL_GAP, shortPort, showEdgeDetail, zigzagPath } from './edgeRouting';
import { linkGeometry, rimDistance } from './floatingEdge';
import { placeBeside, overlapArea } from './labelPlacement';
import { nodeGateway } from './TopologyCanvas';
import { routingOf } from '@/store/topoUiStore';
import { topologyEdgeVisual } from '@/lib/topologyEdgeStyle';
import type { NodeModel } from '@/api/types';

describe('edge routing mode', () => {
  it('defaults to straight and honours a per-project choice (legacy orthogonal reads as straight)', () => {
    expect(DEFAULT_EDGE_ROUTING).toBe('straight');
    expect(routingOf({}, 'p1')).toBe('straight');
    expect(routingOf({ p1: 'curve' }, 'p1')).toBe('curve');
    expect(routingOf({ p1: 'curve' }, 'p2')).toBe('straight');
    expect(routingOf({ p1: 'orthogonal' } as never, 'p1')).toBe('straight');
  });
  it('single links are straight, parallel links fan out symmetrically whatever their direction', () => {
    const b = parallelBends([
      { id: 'one', source: 'a', target: 'c' },
      { id: 'p1', source: 'a', target: 'b' },
      { id: 'p2', source: 'b', target: 'a' },
    ], 'straight');
    expect(b.get('one')).toBe(0);
    // p2 runs b->a, so its sign flips back: both bows end up on opposite sides of the a-b line
    expect(b.get('p1')).toBe(-PARALLEL_GAP / 2);
    expect(b.get('p2')).toBe(-PARALLEL_GAP / 2);
    expect(parallelBends([{ id: 'x', source: 'a', target: 'b' }], 'curve').get('x')).toBeGreaterThan(0);
  });
  it('zigzag alternates around the straight line and ends on target', () => {
    const d = zigzagPath(0, 0, 100, 0);
    expect(d.startsWith('M0,0')).toBe(true);
    expect(d.endsWith('L100,0')).toBe(true);
    expect(d).toMatch(/,4 /);
    expect(d).toMatch(/,-4 /);
  });
});

describe('cable style', () => {
  const v = (media: string | undefined, linkType: 'copper' | 'fiber' | 'wireless') => topologyEdgeVisual({ media, linkType, status: 'up' });
  it('maps copper/fiber/serial/wireless', () => {
    expect(v('cat6', 'copper').stroke).toBe('var(--ng-fg-muted)');
    expect(v('cat6', 'copper').strokeDasharray).toBeUndefined();
    expect(v('smf_os2', 'fiber')).toMatchObject({ stroke: 'var(--ng-fg-muted)', rails: true });
    expect(v('serial', 'copper')).toMatchObject({ stroke: 'var(--ng-fg-muted)', zigzag: true });
    expect(v(undefined, 'wireless').strokeDasharray).toBeTruthy();
  });
  it('unknown status dot is amber', () => {
    expect(topologyEdgeVisual({ media: 'cat6', linkType: 'copper' }).statusFill).toBe('var(--ng-warning)');
  });
});

describe('label LOD + anchors + gateway', () => {
  it('hides port labels below the zoom threshold and shortens IOS names', () => {
    expect(showEdgeDetail(EDGE_DETAIL_MIN_ZOOM - 0.01)).toBe(false);
    expect(showEdgeDetail(EDGE_DETAIL_MIN_ZOOM)).toBe(true);
    expect(shortPort('GigabitEthernet1/0/2')).toBe('Gi1/0/2');
    expect(shortPort('TenGigabitEthernet1/1/1')).toBe('Te1/1/1');
    expect(shortPort('TwoPointFiveGigE0/0/1')).toBe('Tw0/0/1'); // T-18: long name no longer covers the line
    expect(shortPort('ether1')).toBe('ether1');
  });
  it('a straight link starts and ends exactly on each icon edge', () => {
    const a = { cx: 0, cy: 0, hw: 20, hh: 10, round: false }, b = { cx: 200, cy: 0, hw: 20, hh: 10, round: false };
    const g = linkGeometry(a, b);
    expect([g.sx, g.sy, g.tx, g.ty]).toEqual([20, 0, 180, 0]);
    expect(g.path).toBe('M20,0 L180,0');
    const down = linkGeometry(a, { ...b, cx: 0, cy: 100 });
    expect([down.sx, down.sy]).toEqual([0, 10]); // flat icon: the top/bottom face, not a fixed radius
    expect(rimDistance({ hw: 20, hh: 10, round: true }, { x: 0, y: 1 })).toBeCloseTo(10);
    const bent = linkGeometry(a, b, 20);
    expect(bent.path).toMatch(/Q/);
    expect(Math.abs(bent.mid.y)).toBeGreaterThan(15); // bows sideways by about `bend`
  });
  it('labels avoid what is already placed, and the tooltip avoids labels', () => {
    const node = { x: 30, y: -40, w: 60, h: 80 };
    const label = placeBeside({ x: 0, y: 0 }, { x: 1, y: 0 }, 40, 12, [node], { steps: [5, 12, 20, 30, 42, 56, 80, 100], gap: 3, anchor: 'end', maxAlong: 200 });
    expect(overlapArea(label, node)).toBe(0);
    const tip = placeBeside({ x: 120, y: 0 }, { x: 1, y: 0 }, 80, 18, [node, label], { steps: [0, -24, 24, -48, 48], gap: 8, anchor: 'mid' });
    expect(overlapArea(tip, label) + overlapArea(tip, node)).toBe(0);
  });
  it('flags a label with no free spot so the canvas can hide it (R02)', () => {
    const wall = { x: -500, y: -500, w: 1000, h: 1000 };
    expect(placeBeside({ x: 0, y: 0 }, { x: 1, y: 0 }, 40, 12, [wall], { steps: [5, 12], gap: 3, anchor: 'end' }).clear).toBe(false);
    expect(placeBeside({ x: 0, y: 0 }, { x: 1, y: 0 }, 40, 12, [], { steps: [5], gap: 3, anchor: 'end' }).clear).toBe(true);
  });
  it('reads gateway from intent', () => {
    expect(nodeGateway({ intent: { gateway: '10.0.0.1' } } as unknown as NodeModel)).toBe('10.0.0.1');
    expect(nodeGateway({ intent: null } as unknown as NodeModel)).toBeUndefined();
  });
});

describe('avoidNodes captions (RC8 M21)', () => {
  it('bows around a caption box but ignores the cable ends own caption', () => {
    const c = new Map([['a', { x: 0, y: 0 }], ['b', { x: 400, y: 0 }], ['c#cap', { x: 200, y: 10 }], ['a#cap', { x: 20, y: 5 }]]);
    expect(Math.abs(avoidNodes([{ id: 'ab', source: 'a', target: 'b' }], c, new Map([['ab', 0]])).get('ab')!)).toBeGreaterThan(20);
    const own = new Map([['a', { x: 0, y: 0 }], ['b', { x: 400, y: 0 }], ['a#cap', { x: 20, y: 5 }]]);
    expect(avoidNodes([{ id: 'ab', source: 'a', target: 'b' }], own, new Map([['ab', 0]])).get('ab')).toBe(0);
  });
});

describe('avoidNodes (RC7 M21)', () => {
  const centers = new Map([['a', { x: 0, y: 0 }], ['b', { x: 400, y: 0 }], ['c', { x: 200, y: 10 }], ['d', { x: 200, y: 300 }]]);
  it('bows a straight link that passes through another node, away from it', () => {
    const out = avoidNodes([{ id: 'ab', source: 'a', target: 'b' }], centers, new Map([['ab', 0]]));
    expect(Math.abs(out.get('ab')!)).toBeGreaterThan(20);
    expect(out.get('ab')! < 0).toBe(true); // node sits on the +normal side, so the bow goes the other way
  });
  it('leaves clear and already-bent links alone', () => {
    const clear = avoidNodes([{ id: 'ad', source: 'a', target: 'd' }], centers, new Map([['ad', 0]]));
    expect(clear.get('ad')).toBe(0);
    const bent = avoidNodes([{ id: 'ab', source: 'a', target: 'b' }], centers, new Map([['ab', 13]]));
    expect(bent.get('ab')).toBe(13);
  });
});

describe('avoidNodes third node (RC9 M21)', () => {
  it('a bow that clears one node never lands on another', () => {
    // c sits on the chord; d is where the usual bow (away from c) would end up
    const c = new Map([['a', { x: 0, y: 0 }], ['b', { x: 400, y: 0 }], ['c', { x: 200, y: 10 }], ['d', { x: 200, y: -70 }]]);
    const bend = avoidNodes([{ id: 'ab', source: 'a', target: 'b' }], c, new Map([['ab', 0]])).get('ab')!;
    expect(bend).toBeGreaterThan(0); // c is on the +normal side so the nearest-side bow is negative, but d is there: it goes the other way
  });
});
