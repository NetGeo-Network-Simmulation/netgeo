/**
 * LinkLabels — every port label and the link tooltip, placed in one pass so
 * they avoid each other and the device icons/captions (Packet Tracer puts the
 * port name small, along the link, just past its light).
 * Port labels hide below EDGE_DETAIL_MIN_ZOOM; the tooltip shows only for the
 * hovered or selected link.
 */
import { useMemo } from 'react';
import { ViewportPortal, useStore, type Edge, type InternalNode, type Node } from '@xyflow/react';
import { edgeGeometry, iconBox, ICON_TOP, DISC_R } from './floatingEdge';
import { shortPort, showEdgeDetail } from './edgeRouting';
import { placeBeside, textWidth, type Box } from './labelPlacement';
import type { PulseEdgeData } from './PulseEdge';
import type { DeviceNodeData } from './DeviceNode';

const PORT_PX = 9;
const TIP_PX = 10;

/** Icon art box and caption box of a device node: what labels must not cover. */
function nodeBoxes(n: InternalNode<Node>): Box[] {
  const b = iconBox(n);
  const { x, y } = n.internals.positionAbsolute;
  const w = n.measured.width ?? 120, h = n.measured.height ?? 100;
  const d = n.data as DeviceNodeData;
  const top = ICON_TOP + DISC_R * 2 + 2;
  const cw = Math.min(w, Math.max(textWidth(d.name ?? '', 12) + 4, ...[d.ip, d.gateway, d.vendorBadge].map((t) => textWidth(t ?? '', 10))) + 8);
  return [
    { x: b.cx - b.hw, y: b.cy - b.hh, w: b.hw * 2, h: b.hh * 2 },
    { x: x + (w - cw) / 2, y: y + top, w: cw, h: Math.max(0, h - top) },
  ];
}

interface Placed extends Box {
  key: string;
  text: string;
  tip?: boolean;
}

export function LinkLabels({ edges, activeId }: { edges: Edge[]; activeId: string | null }) {
  const nodeLookup = useStore((s) => s.nodeLookup);
  const [vx, vy, zoom] = useStore((s) => s.transform);
  const width = useStore((s) => s.width);
  const height = useStore((s) => s.height);
  const detail = showEdgeDetail(zoom);

  const placed = useMemo(() => {
    // shortcut: viewport-culled O(labels x boxes) scan; add a grid index if a canvas ever shows >1k links at once.
    const m = 80 / zoom;
    const view = { x: -vx / zoom - m, y: -vy / zoom - m, w: width / zoom + 2 * m, h: height / zoom + 2 * m };
    const inView = (p: { x: number; y: number }) => p.x >= view.x && p.x <= view.x + view.w && p.y >= view.y && p.y <= view.y + view.h;
    const taken: Box[] = [];
    for (const n of nodeLookup.values()) {
      if (n.measured.width && inView(n.internals.positionAbsolute)) taken.push(...nodeBoxes(n));
    }
    const out: Placed[] = [];
    let tip: { e: Edge; g: ReturnType<typeof edgeGeometry> } | null = null;
    for (const e of edges) {
      const s = nodeLookup.get(e.source), t = nodeLookup.get(e.target);
      if (!s?.measured.width || !t?.measured.width) continue;
      const data = (e.data ?? {}) as PulseEdgeData;
      const g = edgeGeometry(s, t, data.bend ?? 0);
      if (e.id === activeId && data.label) tip = { e, g };
      if (!detail) continue;
      for (const [x, y, u, text] of [[g.sx, g.sy, g.su, data.aPort], [g.tx, g.ty, g.tu, data.bPort]] as const) {
        const end = { x, y };
        if (!text || !inView(end)) continue;
        const label = shortPort(text);
        const box = placeBeside(end, u, textWidth(label, PORT_PX), 12, taken, {
          steps: [5, 12, 20, 30, 42, 56],
          gap: 3,
          anchor: 'end',
          maxAlong: g.len / 2 - 2,
        });
        taken.push(box);
        out.push({ ...box, key: `${e.id}:${x},${y}`, text: label });
      }
    }
    if (tip) {
      const text = String((tip.e.data as PulseEdgeData).label);
      const u = { x: tip.g.su.x, y: tip.g.su.y };
      const box = placeBeside(tip.g.mid, u, textWidth(text, TIP_PX) + 10, 18, taken, { steps: [0, -24, 24, -48, 48, -72, 72], gap: 8, anchor: 'mid' });
      out.push({ ...box, key: 'tip', text, tip: true });
    }
    return out;
  }, [edges, activeId, nodeLookup, vx, vy, zoom, width, height, detail]);

  return (
    <ViewportPortal>
      {placed.map((l) => (
        <div
          key={l.key}
          aria-hidden
          style={{ transform: `translate(${l.x}px, ${l.y}px)`, width: l.w, height: l.h }}
          className={
            l.tip
              ? 'pointer-events-none absolute left-0 top-0 z-10 whitespace-nowrap rounded-md border border-fg/15 bg-panel text-center text-[10px] leading-[16px] text-fg/80 shadow-glass'
              : 'ng-port-label pointer-events-none absolute left-0 top-0 whitespace-nowrap text-center text-[9px] leading-[12px] text-fg/70'
          }
        >
          {l.text}
        </div>
      ))}
    </ViewportPortal>
  );
}
