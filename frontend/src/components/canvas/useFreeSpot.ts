import { useEffect, useState, type RefObject } from 'react';
import { pickSpot, type Rect, type Spot } from '@/lib/dockLayout';

/**
 * Where inside `area` a `box` covers no `[data-occupant]` element (floating windows, docked panels, rail, toolbar,
 * zoom controls). Re-measured on any DOM/style change or resize, coalesced to one frame; the current spot is kept
 * unless another is strictly freer, so the minimap never jitters.
 */
export function useFreeSpot(area: RefObject<HTMLElement | null>, box: { w: number; h: number }): Spot {
  const [spot, setSpot] = useState<Spot>({ x: 12, y: 12 });
  useEffect(() => {
    let raf = 0;
    const measure = () => {
      raf = 0;
      const a = area.current?.getBoundingClientRect();
      if (!a) return;
      const occupied: Rect[] = [...document.querySelectorAll<HTMLElement>('[data-occupant], .react-flow__controls')]
        .map((el) => el.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)
        .map((r) => ({ x: r.left - a.left, y: r.top - a.top, w: r.width, h: r.height }));
      setSpot((cur) => {
        const next = pickSpot(occupied, box, { w: a.width, h: a.height }, 12, cur);
        return next.x === cur.x && next.y === cur.y ? cur : next;
      });
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(measure); };
    const mo = new MutationObserver(schedule);
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'class', 'data-collapsed'] });
    window.addEventListener('resize', schedule);
    schedule();
    return () => { mo.disconnect(); window.removeEventListener('resize', schedule); if (raf) cancelAnimationFrame(raf); };
  }, [area, box.w, box.h]);
  return spot;
}
