/**
 * LinkLabels — every port label and the link tooltip, placed in one pass so
 * they avoid each other and the device icons/captions (Packet Tracer puts the
 * port name small, along the link, just past its light).
 * Port labels hide below EDGE_DETAIL_MIN_ZOOM; the tooltip shows only for the
 * hovered or selected link.
 */
import { useEffect, useMemo, useState } from 'react';
import { ViewportPortal, useStore, type Edge, type InternalNode, type Node } from '@xyflow/react';
import { edgeGeometry, iconBox, linkSamples, ICON_TOP, DISC_R } from './floatingEdge';
import { shortPort, showEdgeDetail } from './edgeRouting';
import { placeBeside, textWidth, type Box } from './labelPlacement';
import type { PulseEdgeData } from './PulseEdge';
import { type DeviceNodeData } from './DeviceNode';

const PORT_PX = 10;
const PORT_H = 13;
const TIP_PX = 11;

/** Icon art box and caption box of a device node: what labels must not cover. */
function nodeBoxes(n: InternalNode<Node>): Box[] {
  const b = iconBox(n);
  const { x, y } = n.internals.positionAbsolute;
  const w = n.measured.width ?? 144;
  const d = n.data as DeviceNodeData;
  const top = ICON_TOP + DISC_R * 2 + 2;
  const cw = Math.min(w, Math.max(textWidth(d.name ?? '', 13) + 6, ...[d.ip, d.gateway].map((t) => textWidth(t ?? '', 11))) + 8);
  // Height from the content, not n.measured.height: that is still the pre-caption size on the first passes and the lookup Map mutates in place, so the memo never re-ran (RC5 R02).
  const capH = 17 + 14 * [d.ip, d.gateway].filter(Boolean).length;
  const dot = { x: x + w / 2 + DISC_R - 18, y: y + ICON_TOP + DISC_R * 2 - 18, w: 16, h: 16 }; // status dot corner
  return [
    { x: b.cx - b.hw, y: b.cy - b.hh, w: b.hw * 2, h: b.hh * 2 },
    dot,
    { x: x + (w - cw) / 2 - 2, y: y + top, w: cw + 4, h: capH + 2 }, // caption: name, kind, IP, gateway
  ];
}

interface Placed extends Box {
  key: string;
  text: string;
  tip?: boolean;
}

export function LinkLabels({ edges, activeId, moving }: { edges: Edge[]; activeId: string | null; moving: boolean }) {
  const nodeLookup = useStore((s) => s.nodeLookup);
  const [liveVx, liveVy, liveZoom] = useStore((s) => s.transform);
  const liveWidth = useStore((s) => s.width);
  const liveHeight = useStore((s) => s.height);
  const [settled, setSettled] = useState(() => ({ vx: liveVx, vy: liveVy, zoom: liveZoom, width: liveWidth, height: liveHeight }));

  useEffect(() => {
    if (moving) return;
    const next = { vx: liveVx, vy: liveVy, zoom: liveZoom, width: liveWidth, height: liveHeight };
    setSettled((current) => (
      current.vx === next.vx && current.vy === next.vy && current.zoom === next.zoom
        && current.width === next.width && current.height === next.height
        ? current
        : next
    ));
  }, [moving, liveVx, liveVy, liveZoom, liveWidth, liveHeight]);

  const { vx, vy, zoom, width, height } = settled;
  const detail = showEdgeDetail(zoom);

  const placed = useMemo(() => {
    if (!detail && !activeId) return []; // zoomed out with nothing hovered: no label to place, skip the obstacle scan (RC23 T-03)
    // shortcut: viewport-culled O(labels x boxes) scan; add a grid index if a canvas ever shows >1k links at once.
    const m = 80 / zoom;
    const view = { x: -vx / zoom - m, y: -vy / zoom - m, w: width / zoom + 2 * m, h: height / zoom + 2 * m };
    const inView = (p: { x: number; y: number }) => p.x >= view.x && p.x <= view.x + view.w && p.y >= view.y && p.y <= view.y + view.h;
    const taken: Box[] = [];
    const cables: { id: string; box: Box }[] = [];
    for (const n of nodeLookup.values()) {
      if (n.measured.width && inView(n.internals.positionAbsolute)) taken.push(...nodeBoxes(n));
    }
    // Other cables are obstacles too: a label must not sit on a neighbouring cable (RC12 UI-03). Sample the rendered
    // quadratic path, not its chord, so curved links are covered too. The label's own cable stays clear because labels
    // sit `gap` (4 px) off their line. shortcut: skipped above 40 links (cost grows with links x length).
    if (detail && edges.length <= 40) {
      for (const e of edges) {
        const s = nodeLookup.get(e.source), t = nodeLookup.get(e.target);
        if (!s?.measured.width || !t?.measured.width) continue;
        const g = edgeGeometry(s, t, ((e.data ?? {}) as PulseEdgeData).bend ?? 0);
        for (const p of linkSamples(g)) cables.push({ id: e.id, box: { x: p.x - 2, y: p.y - 2, w: 4, h: 4 } });
      }
    }
    const out: Placed[] = [];
    let tip: { e: Edge; g: ReturnType<typeof edgeGeometry> } | null = null;
    // The hovered/selected link claims its label spots first; later, unselected labels hide when they cannot fit.
    const ordered = activeId ? [...edges].sort((a, b) => Number(b.id === activeId) - Number(a.id === activeId)) : edges;
    for (const e of ordered) {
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
        const box = placeBeside(end, u, textWidth(label, PORT_PX), PORT_H, [...taken, ...cables.filter((c) => c.id !== e.id).map((c) => c.box)], {
          steps: [6, 14, 24, 36, 50, 66, 84, 104, 130, 160],
          gap: 4,
          anchor: 'end',
          maxAlong: g.len / 2 - 2,
        });
        const lit = e.id === activeId || s.selected || t.selected;
        if (box.clear) taken.push(box);
        else if (!lit) continue; // would print over a caption, an IP or another label: hide until hover/selection
        out.push({ ...box, key: `${e.id}:${x},${y}`, text: label });
      }
    }
    if (tip) {
      const text = String((tip.e.data as PulseEdgeData).label);
      const u = { x: tip.g.su.x, y: tip.g.su.y };
      const box = placeBeside(tip.g.mid, u, textWidth(text, TIP_PX) + 12, 20, taken, { steps: [0, -28, 28, -56, 56, -84, 84], gap: 10, anchor: 'mid' });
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
              ? 'pointer-events-none absolute left-0 top-0 z-10 whitespace-nowrap rounded-md border border-fg/15 bg-panel text-center text-[11px] leading-[18px] text-fg/80 shadow-glass'
              : 'ng-port-label pointer-events-none absolute left-0 top-0 whitespace-nowrap text-center text-[10px] leading-[13px] text-fg/75'
          }
        >
          {l.text}
        </div>
      ))}
    </ViewportPortal>
  );
}
