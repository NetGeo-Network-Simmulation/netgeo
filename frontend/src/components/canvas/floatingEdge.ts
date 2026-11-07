/**
 * floatingEdge — anchors a cable on the node's 56px icon (not the 120px caption
 * wrapper), on the cardinal side that faces the other node. Pure geometry.
 */
import { Position, type InternalNode, type Node } from '@xyflow/react';

/** DeviceNode layout: wrapper py-1 (4px) + `h-14 w-14` icon disc. Keep in sync. */
export const ICON_TOP = 4;
export const ICON_R = 28;

function iconCentre(n: InternalNode<Node>): { x: number; y: number } {
  const { x, y } = n.internals.positionAbsolute;
  return { x: x + (n.measured.width ?? 0) / 2, y: y + ICON_TOP + ICON_R };
}

export interface FloatingEdgeParams {
  sx: number;
  sy: number;
  tx: number;
  ty: number;
  sourcePos: Position;
  targetPos: Position;
}

/** Side + anchor on the icon rim facing `toward`. */
export function iconAnchor(c: { x: number; y: number }, toward: { x: number; y: number }) {
  const dx = toward.x - c.x;
  const dy = toward.y - c.y;
  if (Math.abs(dx) >= Math.abs(dy)) {
    const right = dx >= 0;
    return { x: c.x + (right ? ICON_R : -ICON_R), y: c.y, pos: right ? Position.Right : Position.Left };
  }
  const down = dy >= 0;
  return { x: c.x, y: c.y + (down ? ICON_R : -ICON_R), pos: down ? Position.Bottom : Position.Top };
}

export function getFloatingEdgeParams(
  source: InternalNode<Node>,
  target: InternalNode<Node>,
): FloatingEdgeParams {
  const sc = iconCentre(source);
  const tc = iconCentre(target);
  const s = iconAnchor(sc, tc);
  const t = iconAnchor(tc, sc);
  return { sx: s.x, sy: s.y, tx: t.x, ty: t.y, sourcePos: s.pos, targetPos: t.pos };
}
