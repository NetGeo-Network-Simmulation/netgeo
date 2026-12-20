/**
 * Insets the canvas must keep clear when fitting or placing: the floating rail,
 * the bottom toolbar, React Flow's own panels and any docked panel lying over
 * the canvas. Each cover pushes the one nearest edge where clearing it costs
 * the least room.
 */
export interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** Full-graph fit may shrink below the pre-RC15 readability floor so a dock never leaves rows outside its reserved viewport. */
export const FIT_MIN_ZOOM = 0.12;

export function coverInsets(canvas: Rect, covers: Rect[], gap = 16): Insets {
  const out: Insets = { top: gap, right: gap, bottom: gap, left: gap };
  const cw = canvas.right - canvas.left, ch = canvas.bottom - canvas.top;
  // Biggest covers first, edges measured from what earlier covers already cleared: a panel parked
  // against a docked inspector (the minimap slides there) still counts as hugging the right edge.
  for (const r of [...covers].sort((a, b) => (b.right - b.left) * (b.bottom - b.top) - (a.right - a.left) * (a.bottom - a.top))) {
    const w = r.right - r.left, h = r.bottom - r.top;
    if (w <= 0 || h <= 0 || r.right <= canvas.left || r.left >= canvas.right || r.bottom <= canvas.top || r.top >= canvas.bottom) continue;
    if (w >= cw * 0.9 && h >= ch * 0.9) continue; // a full-canvas layer is not a cover
    const e = { left: canvas.left + out.left - gap, right: canvas.right - out.right + gap, top: canvas.top + out.top - gap, bottom: canvas.bottom - out.bottom + gap };
    // A floating window or a panel parked mid-canvas is not an edge cover: only covers within 48px of an edge count.
    if (Math.min(r.left - e.left, e.right - r.right, r.top - e.top, e.bottom - r.bottom) > 48) continue;
    // Push whichever nearest edge costs less room: a corner cover (minimap, toolbar) eats one side, not both.
    const lx = r.left - e.left <= e.right - r.right ? (['left', r.right - canvas.left + gap] as const) : (['right', canvas.right - r.left + gap] as const);
    const ty = r.top - e.top <= e.bottom - r.bottom ? (['top', r.bottom - canvas.top + gap] as const) : (['bottom', canvas.bottom - r.top + gap] as const);
    // A tall column (zoom controls, rail, inspector) clears sideways, a wide bar (toolbar, dock, chips) vertically (RC9 N13).
    const [side, px] = h > w * 1.5 ? lx : w > h * 1.5 ? ty : lx[1] <= ty[1] ? lx : ty;
    out[side] = Math.max(out[side], px);
  }
  // Never squeeze the usable area below a third of the canvas.
  const fx = Math.min(1, (cw * 2) / 3 / Math.max(1, out.left + out.right));
  const fy = Math.min(1, (ch * 2) / 3 / Math.max(1, out.top + out.bottom));
  return { top: out.top * fy, bottom: out.bottom * fy, left: out.left * fx, right: out.right * fx };
}

/** Covers currently on screen: rail, toolbar, React Flow panels, docked panel bodies. */
export function canvasCovers(canvasEl: Element): Rect[] {
  const els = [
    ...document.querySelectorAll('nav[aria-label="Primary"], [data-canvas-cover], [data-occupant]'),
    ...canvasEl.querySelectorAll('.react-flow__panel'),
    ...Array.from(document.querySelectorAll('[data-dock-drag]'), (h) => h.parentElement).filter((e): e is HTMLElement => !!e),
  ];
  return els.map((e) => e.getBoundingClientRect());
}

export function viewInsets(canvasEl: Element): Insets {
  return coverInsets(canvasEl.getBoundingClientRect(), canvasCovers(canvasEl));
}

/** Overlay rects lying on the canvas (full-canvas layers excluded), for placement that must clear every one of them. */
export function overlayRects(canvasEl: Element): Rect[] {
  const c = canvasEl.getBoundingClientRect();
  return canvasCovers(canvasEl).filter((r) => {
    const w = r.right - r.left, h = r.bottom - r.top;
    return w > 0 && h > 0 && r.right > c.left && r.left < c.right && r.bottom > c.top && r.top < c.bottom && !(w >= c.width * 0.9 && h >= c.height * 0.9);
  });
}

/**
 * Viewport that shows `b` (flow coords) inside the canvas minus `i`, at most `maxZoom` and never below `minZoom`.
 * Below the floor the graph is NOT shrunk further: its top-left lines up with the visible rect and the user pans (RC8 N17).
 */
export function fitViewport(b: { x: number; y: number; width: number; height: number }, canvas: { width: number; height: number }, i: Insets, minZoom: number, maxZoom = 1) {
  const w = canvas.width - i.left - i.right, h = canvas.height - i.top - i.bottom;
  const zoom = Math.min(maxZoom, Math.max(minZoom, Math.min(w / b.width, h / b.height)));
  return { zoom, x: i.left - b.x * zoom + Math.max(0, (w - b.width * zoom) / 2), y: i.top - b.y * zoom + Math.max(0, (h - b.height * zoom) / 2) };
}

/** Width the docked Inspector takes on the right (theme/shell SIDE_PANEL: 360 px + its 12 px margin), plus a gap. */
const INSPECTOR_W = 384;

/**
 * Nudge a fitted view left, only as far as needed, so the Inspector opens beside the graph instead of over it: selecting
 * a device then never moves the canvas under the pointer. A graph too wide to fit both stays centred.
 */
export function clearInspector<V extends { x: number; zoom: number }>(
  view: V, graph: { x: number; width: number }, canvasW: number, insets: { left: number; right: number },
): V {
  if (insets.right >= INSPECTOR_W) return view;
  const over = view.x + (graph.x + graph.width) * view.zoom - (canvasW - INSPECTOR_W);
  const room = view.x + graph.x * view.zoom - insets.left;
  return over > 0 && over <= room ? { ...view, x: view.x - over } : view;
}
