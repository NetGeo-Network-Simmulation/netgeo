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
import { clampRect, loadDock, resizeRect, saveDock, snapMove, type DockMode, type DockState, type Rect } from '@/lib/dockLayout';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

const vp = () => ({ w: window.innerWidth, h: window.innerHeight });

export function useDock(panel: string, fallback: DockState) {
  const [state, setState] = useState<DockState>(() => loadDock(panel, fallback));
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
  return {
    mode: state.mode,
    rect: state.rect,
    collapsed: state.collapsed === true,
    setMode: (mode: DockMode) => update({ mode }),
    setRect: (rect: Rect) => update({ rect: clampRect(rect, vp().w, vp().h) }),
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
  label, rect, onRect, collapsed = false, onClose, children,
}: { label: string; rect: Rect; onRect: (r: Rect) => void; collapsed?: boolean; onClose?: () => void; children: ReactNode }) {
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
        // Collapsed: keep only the title bar (and the resize grips, which are hidden below).
        'data-[collapsed=true]:[&>:not([data-dock-drag]):not([data-grip])]:hidden',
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
