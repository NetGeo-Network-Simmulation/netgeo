/**
 * Dock/float mechanism shared by Inspector and Console drawer.
 * `useDock` holds mode + rect + collapsed (cached per panel per user in localStorage, which prefsSync mirrors to
 * the server's /api/ui-prefs); `FloatingWindow` is the in-app control window: drag by the title bar (any child
 * marked `data-dock-drag`), resize from 4 edges + 4 corners, collapse to the title bar, raise on click, stay
 * inside the viewport and snap to its edges. `DockToggle` / `CollapseToggle` are the title-bar buttons.
 * Keyboard: the window is a tab stop; Alt+arrows move, Alt+Shift+arrows resize, Esc calls `onClose`.
 * Focus moves into the window when it opens and returns to the opener when it closes.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { PanelBottom, PanelRight, AppWindow, Minus, Maximize2 } from 'lucide-react';
import { clampRect, loadDock, MIN_H, MIN_W, pickSpot, resizeRect, saveDock, snapMove, type DockMode, type DockState, type Rect } from '@/lib/dockLayout';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

const vp = () => ({ w: window.innerWidth, h: window.innerHeight });

// The Console is itself the bottom dock it is leaving, so it must not count it as an obstacle.
// The rail and the selected node are obstacles too: a window opened over them hides the very thing being worked on (RC9 M08).
export const overlayElementsFor = (panel: string) => [...document.querySelectorAll(`nav[aria-label="Primary"], .react-flow__node.selected, .react-flow__minimap, .react-flow__controls, [data-topo-toolbar], [data-floating-window]:not([data-dock-panel="${panel}"]), ${panel === 'console-drawer' ? '[data-docked="right"]' : '[data-docked="bottom"]'}`)];

// The app header stays reachable: a window never opens over it.
const headerPx = () => Math.max(0, Math.round((document.querySelector('header')?.getBoundingClientRect().bottom ?? 12) - 12));

const hit = (a: Rect, b: Rect) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
const hitArea = (a: Rect, b: Rect) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
  * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/**
 * `rect` itself if it covers no canvas control, rail or other panel; otherwise a nearby rect with zero overlap, shrinking
 * against a panel only when the same-size positions are full. This is shared by every floating/docked panel (UI-04/06/10).
 */
export function clearOfOverlays(rect: Rect, others: Element[] = overlayElementsFor('')): Rect {
  const occupied: Rect[] = others.map((e) => e.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0).map((r) => ({ x: r.left, y: r.top, w: r.width, h: r.height }));
  if (!occupied.some((o) => hit(rect, o))) return rect;
  // A wide band (the docked Console) leaves a short strip above it: shrink the window to fit that strip rather than hide the columns under it.
  const band = occupied.filter((o) => o.w > vp().w * 0.5 && o.y > 100).reduce((m, o) => Math.min(m, o.y - 24), Infinity);
  const fitted = { ...rect, h: Math.max(200, Math.min(rect.h, band - headerPx())) };
  const spot = pickSpot(occupied, { w: fitted.w, h: fitted.h }, vp(), 12);
  let out = clampRect({ ...fitted, ...spot, y: Math.max(spot.y, 12 + headerPx()) }, vp().w, vp().h);
  const minW = Math.min(MIN_W, vp().w), minH = Math.min(MIN_H, vp().h);
  const viewport = vp();
  const blockers = [{ x: 0, y: 0, w: viewport.w, h: headerPx() }, ...occupied];
  const fitsViewport = (r: Rect) => r.x >= 0 && r.y >= 0 && r.x + r.w <= viewport.w && r.y + r.h <= viewport.h;
  const candidatesAround = (blocker: Rect): Rect[] => {
    const gap = 12;
    const sameSize = [
      { ...out, y: blocker.y - out.h - gap },
      { ...out, y: blocker.y + blocker.h + gap },
      { ...out, x: blocker.x - out.w - gap },
      { ...out, x: blocker.x + blocker.w + gap },
    ];
    const trimWidth = [
      { ...out, w: blocker.x - gap - out.x },
      { ...out, x: blocker.x + blocker.w + gap, w: out.x + out.w - (blocker.x + blocker.w + gap) },
    ];
    const trimHeight = [
      { ...out, h: blocker.y - gap - out.y },
      { ...out, y: blocker.y + blocker.h + gap, h: out.y + out.h - (blocker.y + blocker.h + gap) },
    ];
    return [...sameSize, ...trimWidth, ...trimHeight].filter((r) => fitsViewport(r) && r.w >= minW && r.h >= minH);
  };
  // Resolve one colliding control/panel at a time. A compound case (Inspector + bottom toolbar) is handled by the second
  // pass after the first shrink/move; the loop is bounded by the blocker count.
  for (let pass = 0; pass < blockers.length + 2; pass++) {
    const collision = blockers.find((b) => hit(out, b));
    if (!collision) return out;
    const currentOverlap = blockers.reduce((n, b) => n + hitArea(out, b), 0);
    const next = candidatesAround(collision)
      .map((r) => ({ r, overlap: blockers.reduce((n, b) => n + hitArea(r, b), 0) }))
      .sort((a, b) => a.overlap - b.overlap || b.r.w * b.r.h - a.r.w * a.r.h)[0];
    if (!next || (next.overlap >= currentOverlap && currentOverlap > 0)) break;
    out = next.r;
  }
  // No spot is free of everything on a small screen: trim the window instead of covering the toolbar, the rail or the selected node (RC9 M08).
  const rects = (sel: string) => others.filter((e) => e.matches(sel)).map((e) => e.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0).map((r) => ({ x: r.left, y: r.top, w: r.width, h: r.height }));
  for (const g of rects('[data-topo-toolbar], .react-flow__node.selected')) {
    if (!hit(out, g)) continue;
    const below = { ...out, y: g.y + g.h + 12, h: out.y + out.h - (g.y + g.h + 12) }, above = { ...out, h: g.y - 12 - out.y };
    out = [below, above].filter((c) => c.h >= 200).sort((a, b) => b.h - a.h)[0] ?? out;
  }
  for (const g of rects('nav[aria-label="Primary"]')) {
    if (hit(out, g) && out.w - (g.x + g.w + 12 - out.x) >= 320) out = { ...out, w: out.w - (g.x + g.w + 12 - out.x), x: g.x + g.w + 12 };
  }
  return out;
}

export function useDock(panel: string, fallback: DockState) {
  const [state, setState] = useState<DockState>(() => {
    const s = loadDock(panel, fallback);
    // Restored floating panels also re-measure: a saved rect can be stale after the window or its neighbours changed.
    return s.mode === 'floating' ? { ...s, rect: clearOfOverlays(s.rect, overlayElementsFor(panel)) } : s;
  });
  // Always write against the latest state so two quick changes (mode then rect) never clobber each other.
  const ref = useRef(state);
  ref.current = state;
  const update = useCallback(
    (patch: Partial<DockState>) => {
      const next = { ...ref.current, ...patch };
      ref.current = next;
      setState(next);
      saveDock(panel, next);
    },
    [panel],
  );
  useEffect(() => {
    if (state.mode !== 'floating' || state.collapsed) return;
    let raf = 0;
    let ro: ResizeObserver | null = null;
    const refit = () => {
      raf = 0;
      const obstacles = overlayElementsFor(panel);
      if (ro) {
        ro.disconnect();
        for (const el of obstacles) ro.observe(el);
      }
      const next = clearOfOverlays(ref.current.rect, obstacles);
      const current = ref.current.rect;
      if (next.x !== current.x || next.y !== current.y || next.w !== current.w || next.h !== current.h) update({ rect: next });
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(refit); };
    ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule);
    const mo = new MutationObserver(schedule);
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'data-collapsed', 'data-docked'] });
    window.addEventListener('resize', schedule);
    const timer = window.setTimeout(schedule, 250);
    schedule();
    return () => {
      mo.disconnect();
      ro?.disconnect();
      window.removeEventListener('resize', schedule);
      window.clearTimeout(timer);
      if (raf) cancelAnimationFrame(raf);
    };
  }, [panel, state.collapsed, state.mode, update]);
  return {
    mode: state.mode,
    rect: state.rect,
    collapsed: state.collapsed === true,
    setMode: (mode: DockMode) => {
      update(mode === 'floating' ? { mode, rect: clearOfOverlays(ref.current.rect, overlayElementsFor(panel)) } : { mode });
      // Leaving the dock moves the toolbar back to its corner: measure again once that has painted (RC9 M08).
      if (mode === 'floating') setTimeout(() => {
        if (ref.current.mode === 'floating') update({ rect: clearOfOverlays(ref.current.rect, overlayElementsFor(panel)) });
      }, 250);
    },
    setRect: (rect: Rect) => {
      const next = clampRect(rect, vp().w, vp().h);
      update({ rect: ref.current.mode === 'floating' ? clearOfOverlays(next, overlayElementsFor(panel)) : next });
    },
    setCollapsed: (collapsed: boolean) => update({ collapsed }),
  };
}

let topZ = 0;

const EDGES = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'] as const;
const EDGE_CLASS: Record<(typeof EDGES)[number], string> = {
  n: 'inset-x-3 top-0 h-1.5 cursor-ns-resize',
  s: 'inset-x-3 bottom-0 h-1.5 cursor-ns-resize',
  e: 'inset-y-3 right-0 w-1.5 cursor-ew-resize',
  w: 'inset-y-3 left-0 w-1.5 cursor-ew-resize',
  ne: 'right-0 top-0 h-3 w-3 cursor-nesw-resize',
  nw: 'left-0 top-0 h-3 w-3 cursor-nwse-resize',
  se: 'bottom-0 right-0 h-3 w-3 cursor-nwse-resize',
  sw: 'bottom-0 left-0 h-3 w-3 cursor-nesw-resize',
};

export function FloatingWindow({
  label, rect, onRect, collapsed = false, onClose, panel, children,
}: { label: string; rect: Rect; onRect: (r: Rect) => void; collapsed?: boolean; onClose?: () => void; /** dock id, so other panels can tell this window from their own */ panel?: string; children: ReactNode }) {
  const [z, setZ] = useState(0);
  const root = useRef<HTMLElement>(null);
  const drag = useRef<{ edge: string; px: number; py: number; r: Rect } | null>(null);
  const [live, setLive] = useState<Rect | null>(null);
  const shown = clampRect(live ?? rect, vp().w, vp().h);

  // Re-clamp when the viewport shrinks so the window can't be stranded off-screen.
  useEffect(() => {
    const f = () => onRect(clampRect(rect, vp().w, vp().h));
    window.addEventListener('resize', f);
    return () => window.removeEventListener('resize', f);
  }, [rect, onRect]);

  // Focus management: take focus on open, hand it back to the opener on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    root.current?.focus({ preventScroll: true });
    return () => { if (opener?.isConnected) opener.focus({ preventScroll: true }); };
  }, []);

  const focus = () => setZ(++topZ);
  const begin = (edge: string) => (e: React.PointerEvent) => {
    if (edge === 'move') {
      const t = e.target as HTMLElement;
      if (!t.closest('[data-dock-drag]') || t.closest('button,input,select,a,[role=tab]')) return;
    }
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { edge, px: e.clientX, py: e.clientY, r: shown };
    e.stopPropagation();
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.px, dy = e.clientY - d.py;
    setLive(d.edge === 'move' ? snapMove({ ...d.r, x: d.r.x + dx, y: d.r.y + dy }, vp().w, vp().h) : resizeRect(d.r, d.edge, dx, dy, vp().w, vp().h));
  };
  const end = () => {
    if (drag.current && live) onRect(live);
    drag.current = null;
    setLive(null);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape' && onClose) { e.stopPropagation(); onClose(); return; }
    if (!e.altKey || !e.key.startsWith('Arrow')) return;
    e.preventDefault();
    const step = 24;
    const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0;
    const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0;
    onRect(e.shiftKey ? { ...shown, w: shown.w + dx, h: shown.h + dy } : snapMove({ ...shown, x: shown.x + dx, y: shown.y + dy }, vp().w, vp().h));
  };

  return (
    <section
      ref={root}
      role="dialog"
      aria-modal="false"
      aria-label={`${label} (floating window; Alt+arrows move, Alt+Shift+arrows resize, Esc closes)`}
      tabIndex={0}
      data-floating-window
      data-dock-panel={panel}
      data-occupant
      data-collapsed={collapsed}
      onPointerDownCapture={focus}
      onFocus={focus}
      onPointerDown={begin('move')}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={onKey}
      className={cn(
        'glass-strong pointer-events-auto fixed flex flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg outline-none focus-visible:ring-2 focus-visible:ring-fg/40',
        zc.dock,
      )}
      style={{ left: shown.x, top: shown.y, width: shown.w, ...(collapsed ? {} : { height: shown.h }), zIndex: 300 + z }}
    >
      {children}
      {!collapsed &&
        EDGES.map((edge) => (
          <div
            key={edge}
            data-grip
            role="separator"
            aria-label={`Resize ${label} from ${edge}`}
            onPointerDown={begin(edge)}
            onPointerMove={move}
            onPointerUp={end}
            onPointerCancel={end}
            className={cn('absolute z-10', EDGE_CLASS[edge])}
          >
            {edge === 'se' && <span className="absolute bottom-1 right-1 h-2 w-2 border-b-2 border-r-2 border-fg/30" />}
          </div>
        ))}
    </section>
  );
}

/** Header button: swaps docked <-> floating. `edge` picks the docked icon. */
export function DockToggle({ mode, onChange, edge }: { mode: DockMode; onChange: (m: DockMode) => void; edge: 'right' | 'bottom' }) {
  const floating = mode === 'floating';
  const Icon = floating ? (edge === 'right' ? PanelRight : PanelBottom) : AppWindow;
  const text = floating ? `Dock ${edge}` : 'Float as window';
  return (
    <button
      onClick={() => onChange(floating ? 'docked' : 'floating')}
      aria-label={text}
      title={text}
      className="grid h-6 w-6 place-items-center rounded text-fg/50 transition-colors hover:bg-fg/10 hover:text-fg/80 focus-visible:ring-2 focus-visible:ring-fg/40"
    >
      <Icon className="h-3.5 w-3.5" />
    </button>
  );
}

/** Header button for floating windows only: collapse to the title bar / restore. */
export function CollapseToggle({ collapsed, onChange }: { collapsed: boolean; onChange: (c: boolean) => void }) {
  const Icon = collapsed ? Maximize2 : Minus;
  const text = collapsed ? 'Restore window' : 'Minimize window';
  return (
    <button
      onClick={() => onChange(!collapsed)}
      aria-label={text}
      aria-expanded={!collapsed}
      title={text}
      className="grid h-6 w-6 place-items-center rounded text-fg/50 transition-colors hover:bg-fg/10 hover:text-fg/80 focus-visible:ring-2 focus-visible:ring-fg/40"
    >
      <Icon className="h-3.5 w-3.5" />
    </button>
  );
}
