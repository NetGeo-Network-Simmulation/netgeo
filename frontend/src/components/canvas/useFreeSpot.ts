import { useEffect, useState, type RefObject } from 'react';
import { pickSpot, type Rect, type Spot } from '@/lib/dockLayout';

/**
 * Where inside `area` a `box` covers no `[data-occupant]` element (floating windows, docked panels, rail, toolbar,
 * zoom controls). Re-measured on any DOM/style change or resize, coalesced to one frame; the choice is a pure function of the layout,
 * so the minimap never jitters.
 */
export function useFreeSpot(area: RefObject<HTMLElement | null>, box: { w: number; h: number }): Spot & { dockRight: number; dockBottom: number; lift: number; narrow: boolean } {
  const [spot, setSpot] = useState<Spot>({ x: 12, y: 12 });
  const [dockRight, setDockRight] = useState(0);
  const [dockBottom, setDockBottom] = useState(0);
  const [lift, setLift] = useState(0);
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    let raf = 0;
    const measure = () => {
      raf = 0;
      const a = area.current?.getBoundingClientRect();
      if (!a) return;
      const occupied: Rect[] = [...document.querySelectorAll<HTMLElement>('[data-occupant]:not(.react-flow__controls)')]
        .map((el) => el.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)
        .map((r) => ({ x: r.left - a.left, y: r.top - a.top, w: r.width, h: r.height }));
      // A docked right panel overlays the canvas: its width, so right-pinned controls can sit beside it.
      const dock = document.querySelector('[data-docked="right"]')?.getBoundingClientRect();
      let dw = dock && dock.width > 0 ? Math.max(0, Math.round(a.right - dock.left)) : 0;
      // A floating window hugging the right edge over the controls' band (narrow Inspector) pushes them left too (RC7 M06).
      // Vertical overlap is judged on the controls' real rect (their height never depends on the horizontal shift, so this cannot oscillate).
      const cr = document.querySelector('.react-flow__controls')?.getBoundingClientRect();
      if (cr) for (const o of occupied) if (o.x + o.w > a.width - 80 && o.w < a.width * 0.6 && o.y < cr.bottom - a.top && o.y + o.h > cr.top - a.top) dw = Math.max(dw, Math.round(a.width - o.x));
      setDockRight((cur) => (cur === dw ? cur : dw));
      // Too little canvas left beside a docked panel for a minimap on top of the zoom controls and toolbar (RC8 N13).
      // A narrow-screen Inspector is a floating window, not data-docked: count any tall panel hugging the right edge too (RC9 N13).
      const hug = occupied.reduce((m, o) => (o.x + o.w >= a.width - 40 && o.w < a.width * 0.6 && o.h > a.height * 0.5 ? Math.max(m, Math.round(a.width - o.x)) : m), dw);
      setNarrow(a.width - hug < 700);
      // A docked bottom Console overlays the canvas: lift bottom-right controls above it (RC6 N04).
      const db = document.querySelector('[data-docked="bottom"]')?.getBoundingClientRect();
      const dh = db && db.height > 0 ? Math.max(0, Math.round(a.bottom - db.top)) : 0;
      setDockBottom((cur) => (cur === dh ? cur : dh));
      // Pure function of the occupants (no "keep the old spot"): the same layout always yields the same corner.
      const next = pickSpot(occupied, box, { w: a.width, h: a.height }, 12);
      setSpot((cur) => (next.x === cur.x && next.y === cur.y ? cur : next));
      // Zoom controls share the right edge: when the minimap takes the bottom-right corner they stack above it.
      const atBR = next.x + box.w >= a.width - dw - 24 && next.y + box.h >= a.height - dh - 24;
      // A wide toolbar can reach under the controls when the canvas is narrow: lift them above it (RC8 N13).
      const tb = document.querySelector('[data-topo-toolbar]')?.getBoundingClientRect();
      const overToolbar = tb && tb.width > 0 && a.width - dw - 15 - 34 < tb.right - a.left + 8 ? Math.max(0, Math.round(a.bottom - dh - 15 - tb.top + 8)) : 0;
      const nextLift = Math.max(atBR ? box.h + 12 : 0, overToolbar);
      setLift((cur) => (cur === nextLift ? cur : nextLift));
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(measure); };
    // Node/edge/viewport changes inside the graph (every drag and zoom frame) never move an occupant; re-measuring on them
    // forced a full layout of the canvas each frame (RC23 T-03).
    const mo = new MutationObserver((recs) => { if (recs.some((r) => !(r.target as Element).closest?.('.react-flow__renderer'))) schedule(); });
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'class', 'data-collapsed'] });
    window.addEventListener('resize', schedule);
    schedule();
    return () => { mo.disconnect(); window.removeEventListener('resize', schedule); if (raf) cancelAnimationFrame(raf); };
  }, [area, box.w, box.h]);
  return { ...spot, dockRight, dockBottom, lift, narrow };
}
