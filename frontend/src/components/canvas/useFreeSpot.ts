import { useEffect, useState, type RefObject } from 'react';
import { pickSpot, type Rect, type Spot } from '@/lib/dockLayout';

/**
 * Where inside `area` a `box` covers no `[data-occupant]` element (floating windows, docked panels, rail, toolbar,
 * zoom controls). Re-measured on any DOM/style change or resize, coalesced to one frame; the choice is a pure function of the layout,
 * so the minimap never jitters.
 */
export function useFreeSpot(area: RefObject<HTMLElement | null>, box: { w: number; h: number }): Spot & { dockRight: number; dockBottom: number; lift: number } {
  const [spot, setSpot] = useState<Spot>({ x: 12, y: 12 });
  const [dockRight, setDockRight] = useState(0);
  const [dockBottom, setDockBottom] = useState(0);
  const [lift, setLift] = useState(0);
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
      const dw = dock && dock.width > 0 ? Math.max(0, Math.round(a.right - dock.left)) : 0;
      setDockRight((cur) => (cur === dw ? cur : dw));
      // A docked bottom Console overlays the canvas: lift bottom-right controls above it (RC6 N04).
      const db = document.querySelector('[data-docked="bottom"]')?.getBoundingClientRect();
      const dh = db && db.height > 0 ? Math.max(0, Math.round(a.bottom - db.top)) : 0;
      setDockBottom((cur) => (cur === dh ? cur : dh));
      // Pure function of the occupants (no "keep the old spot"): the same layout always yields the same corner.
      const next = pickSpot(occupied, box, { w: a.width, h: a.height }, 12);
      setSpot((cur) => (next.x === cur.x && next.y === cur.y ? cur : next));
      // Zoom controls share the right edge: when the minimap takes the bottom-right corner they stack above it.
      const atBR = next.x + box.w >= a.width - dw - 24 && next.y + box.h >= a.height - dh - 24;
      setLift(atBR ? box.h + 12 : 0);
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(measure); };
    const mo = new MutationObserver(schedule);
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'class', 'data-collapsed'] });
    window.addEventListener('resize', schedule);
    schedule();
    return () => { mo.disconnect(); window.removeEventListener('resize', schedule); if (raf) cancelAnimationFrame(raf); };
  }, [area, box.w, box.h]);
  return { ...spot, dockRight, dockBottom, lift };
}
