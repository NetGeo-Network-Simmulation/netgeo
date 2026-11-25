/**
 * floatingEdge — Packet Tracer style link geometry. A cable aims from the centre
 * of one device drawing to the other and is clipped where it meets each drawing,
 * so its end (and the link light drawn on it) sits exactly on the icon's edge.
 * Parallel links bow apart with a gentle quadratic curve. Pure geometry.
 */
import type { InternalNode, Node } from '@xyflow/react';
import { iconBounds, type NetworkIconKind } from '@/components/icons/NetworkDeviceIcon';

/** DeviceNode layout: wrapper py-1 (4px) + 72px icon disc holding a 60px icon. Keep in sync. */
export const ICON_TOP = 4;
export const DISC_R = 36;
const ICON_PX = 60;
const SCALE = ICON_PX / 24;

type P = { x: number; y: number };

/** Art box of a node's icon in flow coords plus whether it is round (puck/dish). */
export function iconBox(n: InternalNode<Node>) {
  const { x, y } = n.internals.positionAbsolute;
  const d = n.data as { iconKind?: NetworkIconKind; icon?: string };
  const [x0, y0, x1, y1] = d.iconKind && !d.icon ? iconBounds(d.iconKind) : [2, 2, 22, 22];
  const ox = x + (n.measured.width ?? 0) / 2 - ICON_PX / 2;
  const oy = y + ICON_TOP + DISC_R - ICON_PX / 2;
  return {
    cx: ox + ((x0 + x1) / 2) * SCALE,
    cy: oy + ((y0 + y1) / 2) * SCALE,
    hw: ((x1 - x0) / 2) * SCALE,
    hh: ((y1 - y0) / 2) * SCALE,
    round: d.iconKind === 'router' || d.iconKind === 'ptp-radio',
  };
}
export type IconBox = ReturnType<typeof iconBox>;

/** Distance from the box centre to its rim along unit vector u. */
export function rimDistance(b: Pick<IconBox, 'hw' | 'hh' | 'round'>, u: P): number {
  if (b.round) return 1 / Math.hypot(u.x / b.hw, u.y / b.hh);
  return Math.min(Math.abs(u.x) > 1e-6 ? b.hw / Math.abs(u.x) : Infinity, Math.abs(u.y) > 1e-6 ? b.hh / Math.abs(u.y) : Infinity);
}

const unit = (a: P, b: P): P => {
  const dx = b.x - a.x, dy = b.y - a.y;
  const l = Math.hypot(dx, dy);
  // Coincident/stacked nodes have no direction. A fixed rightward fallback keeps every derived SVG number finite.
  return l > 1e-9 ? { x: dx / l, y: dy / l } : { x: 1, y: 0 };
};

export interface LinkGeometry {
  sx: number;
  sy: number;
  tx: number;
  ty: number;
  path: string;
  /** Quadratic control point for a curved link, or null for a straight one. */
  control: P | null;
  /** Point halfway along the drawn link. */
  mid: P;
  /** Unit direction the cable leaves the source / target icon. */
  su: P;
  tu: P;
  len: number;
}

/** `bend` = sideways offset of the link's midpoint in px (0 = straight). */
export function linkGeometry(a: IconBox, b: IconBox, bend = 0): LinkGeometry {
  const ac = { x: a.cx, y: a.cy }, bc = { x: b.cx, y: b.cy };
  const n = unit(ac, bc);
  const q = { x: (a.cx + b.cx) / 2 - n.y * bend * 2, y: (a.cy + b.cy) / 2 + n.x * bend * 2 };
  const su = bend ? unit(ac, q) : n;
  const tu = bend ? unit(bc, q) : { x: -n.x, y: -n.y };
  const ra = rimDistance(a, su), rb = rimDistance(b, tu);
  const sx = a.cx + su.x * ra, sy = a.cy + su.y * ra, tx = b.cx + tu.x * rb, ty = b.cy + tu.y * rb;
  const r = (v: number) => +v.toFixed(2);
  const path = bend ? `M${r(sx)},${r(sy)} Q${r(q.x)},${r(q.y)} ${r(tx)},${r(ty)}` : `M${r(sx)},${r(sy)} L${r(tx)},${r(ty)}`;
  const mid = bend ? { x: 0.25 * sx + 0.5 * q.x + 0.25 * tx, y: 0.25 * sy + 0.5 * q.y + 0.25 * ty } : { x: (sx + tx) / 2, y: (sy + ty) / 2 };
  return { sx, sy, tx, ty, path, control: bend ? q : null, mid, su, tu, len: Math.hypot(tx - sx, ty - sy) };
}

/** Geometry of a rendered edge from its two internal nodes. */
export function edgeGeometry(source: InternalNode<Node>, target: InternalNode<Node>, bend = 0): LinkGeometry {
  return linkGeometry(iconBox(source), iconBox(target), bend);
}

/** Points along the cable path, including its actual quadratic curve when bent. */
export function linkSamples(g: Pick<LinkGeometry, 'sx' | 'sy' | 'tx' | 'ty' | 'control'>, step = 4): P[] {
  const steps = Math.max(2, Math.ceil(Math.hypot(g.tx - g.sx, g.ty - g.sy) / step));
  const out: P[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (g.control) {
      const u = 1 - t;
      out.push({
        x: u * u * g.sx + 2 * u * t * g.control.x + t * t * g.tx,
        y: u * u * g.sy + 2 * u * t * g.control.y + t * t * g.ty,
      });
    } else {
      out.push({ x: g.sx + (g.tx - g.sx) * t, y: g.sy + (g.ty - g.sy) * t });
    }
  }
  return out;
}
