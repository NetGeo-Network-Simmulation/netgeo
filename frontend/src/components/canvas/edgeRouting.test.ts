import { Position } from '@xyflow/react';
import { describe, expect, it } from 'vitest';
import { DEFAULT_EDGE_ROUTING, edgePath, EDGE_DETAIL_MIN_ZOOM, showEdgeDetail, zigzagPath } from './edgeRouting';
import { iconAnchor, ICON_R } from './floatingEdge';
import { portLabelPos } from './PulseEdge';
import { nodeGateway } from './TopologyCanvas';
import { routingOf } from '@/store/topoUiStore';
import { topologyEdgeVisual } from '@/lib/topologyEdgeStyle';
import type { NodeModel } from '@/api/types';

const pts = { sourceX: 0, sourceY: 0, sourcePosition: Position.Right, targetX: 100, targetY: 60, targetPosition: Position.Left };

describe('edge routing mode', () => {
  it('defaults to orthogonal and honours a per-project choice', () => {
    expect(DEFAULT_EDGE_ROUTING).toBe('orthogonal');
    expect(routingOf({}, 'p1')).toBe('orthogonal');
    expect(routingOf({ p1: 'curve' }, 'p1')).toBe('curve');
    expect(routingOf({ p1: 'curve' }, 'p2')).toBe('orthogonal');
  });
  it('orthogonal path has no cubic curves, curve path does', () => {
    expect(edgePath('orthogonal', pts)[0]).not.toMatch(/C/);
    expect(edgePath('curve', pts)[0]).toMatch(/C/);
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
  it('hides port labels below the zoom threshold', () => {
    expect(showEdgeDetail(EDGE_DETAIL_MIN_ZOOM - 0.01)).toBe(false);
    expect(showEdgeDetail(EDGE_DETAIL_MIN_ZOOM)).toBe(true);
    expect(portLabelPos(0, 0, Position.Left).anchor).toBe('end');
  });
  it('anchors on the icon rim facing the peer', () => {
    expect(iconAnchor({ x: 0, y: 0 }, { x: 200, y: 10 })).toMatchObject({ x: ICON_R, y: 0, pos: Position.Right });
    expect(iconAnchor({ x: 0, y: 0 }, { x: 5, y: -90 })).toMatchObject({ x: 0, y: -ICON_R, pos: Position.Top });
  });
  it('reads gateway from intent', () => {
    expect(nodeGateway({ intent: { gateway: '10.0.0.1' } } as unknown as NodeModel)).toBe('10.0.0.1');
    expect(nodeGateway({ intent: null } as unknown as NodeModel)).toBeUndefined();
  });
});
