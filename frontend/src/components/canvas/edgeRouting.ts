/** Pure edge helpers: routing mode path, serial zig-zag, label level-of-detail. */
import { getBezierPath, getSmoothStepPath, type Position } from '@xyflow/react';

export type EdgeRouting = 'orthogonal' | 'curve';
export const DEFAULT_EDGE_ROUTING: EdgeRouting = 'orthogonal';
/** Below this zoom, port labels hide so dense topologies stay clean. */
export const EDGE_DETAIL_MIN_ZOOM = 0.7;

export const showEdgeDetail = (zoom: number) => zoom >= EDGE_DETAIL_MIN_ZOOM;

export interface PathPoints {
  sourceX: number;
  sourceY: number;
  sourcePosition: Position;
  targetX: number;
  targetY: number;
  targetPosition: Position;
}

/** [path, labelX, labelY] for the chosen routing mode. */
export function edgePath(mode: EdgeRouting, p: PathPoints): [string, number, number] {
  if (mode === 'curve') {
    const [d, x, y] = getBezierPath(p);
    return [d, x, y];
  }
  const [d, x, y] = getSmoothStepPath({ ...p, borderRadius: 2 });
  return [d, x, y];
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

/**
 * Edge label anchor, or null when it should stay hidden. Hidden at low zoom and on
 * edges too short to clear both node captions, unless the edge is selected; shifted
 * off the line so it never sits on the cable or a node.
 */
export function edgeLabelAnchor(sx: number, sy: number, tx: number, ty: number, zoom: number, selected: boolean) {
  const len = Math.hypot(tx - sx, ty - sy);
  if (!selected && (!showEdgeDetail(zoom) || len < 120)) return null;
  const nx = len ? -(ty - sy) / len : 0, ny = len ? (tx - sx) / len : -1;
  const d = 14 + Math.abs(nx) * 58; // near-vertical edges: clear the line by half the label width
  return { x: (sx + tx) / 2 + nx * d, y: (sy + ty) / 2 + ny * 14 };
}
