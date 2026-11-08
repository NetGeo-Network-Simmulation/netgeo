/**
 * Dock/float mechanism shared by Inspector and Console drawer.
 * `useDock` holds mode + rect (persisted per panel per user); `FloatingWindow`
 * is the draggable/resizable in-app window; `DockToggle` is the header button.
 * Drag: any child marked `data-dock-drag` (the panel header). Keyboard: with the
 * window focused, Alt+arrows move, Alt+Shift+arrows resize. Esc does nothing here.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { PanelBottom, PanelRight, AppWindow } from 'lucide-react';
import { clampRect, loadDock, saveDock, type DockMode, type DockState, type Rect } from '@/lib/dockLayout';
import { useAuthStore } from '@/store/authStore';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

const vp = () => ({ w: window.innerWidth, h: window.innerHeight });

export function useDock(panel: string, fallback: DockState) {
  const user = useAuthStore((s) => s.username) ?? '';
  const [state, setState] = useState<DockState>(() => loadDock(panel, user, fallback));
  const update = useCallback(
    (next: DockState) => {
      setState(next);
      saveDock(panel, user, next);
    },
    [panel, user],
  );
  return {
    mode: state.mode,
    rect: state.rect,
    setMode: (mode: DockMode) => update({ ...state, mode }),
    setRect: (rect: Rect) => update({ ...state, rect: clampRect(rect, vp().w, vp().h) }),
  };
}

let topZ = 0;

export function FloatingWindow({
  label, rect, onRect, children,
}: { label: string; rect: Rect; onRect: (r: Rect) => void; children: ReactNode }) {
  const [z, setZ] = useState(0);
  const drag = useRef<{ kind: 'move' | 'size'; px: number; py: number; r: Rect } | null>(null);
  const [live, setLive] = useState<Rect | null>(null);
  const shown = clampRect(live ?? rect, vp().w, vp().h);

  // Re-clamp when the viewport shrinks so the window can't be stranded off-screen.
  useEffect(() => {
    const f = () => onRect(clampRect(rect, vp().w, vp().h));
    window.addEventListener('resize', f);
    return () => window.removeEventListener('resize', f);
  }, [rect, onRect]);

  const focus = () => setZ(++topZ);
  const begin = (kind: 'move' | 'size') => (e: React.PointerEvent) => {
    if (kind === 'move' && !(e.target as HTMLElement).closest('[data-dock-drag]')) return;
    if (kind === 'move' && (e.target as HTMLElement).closest('button,input,select,a')) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { kind, px: e.clientX, py: e.clientY, r: shown };
    e.stopPropagation();
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.px, dy = e.clientY - d.py;
    setLive(clampRect(d.kind === 'move' ? { ...d.r, x: d.r.x + dx, y: d.r.y + dy } : { ...d.r, w: d.r.w + dx, h: d.r.h + dy }, vp().w, vp().h));
  };
  const end = () => {
    if (drag.current && live) onRect(live);
    drag.current = null;
    setLive(null);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (!e.altKey || !e.key.startsWith('Arrow')) return;
    e.preventDefault();
    const s = e.shiftKey ? 'size' : 'move';
    const step = 24;
    const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0;
    const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0;
    onRect(s === 'move' ? { ...shown, x: shown.x + dx, y: shown.y + dy } : { ...shown, w: shown.w + dx, h: shown.h + dy });
  };

  return (
    <section
      role="dialog"
      aria-modal="false"
      aria-label={`${label} (floating, Alt+arrows move, Alt+Shift+arrows resize)`}
      tabIndex={-1}
      data-floating-window
      onPointerDownCapture={focus}
      onFocus={focus}
      onPointerDown={begin('move')}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={onKey}
      className={cn('glass-strong pointer-events-auto fixed flex flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg', zc.dock)}
      style={{ left: shown.x, top: shown.y, width: shown.w, height: shown.h, zIndex: 300 + z }}
    >
      {children}
      <div
        onPointerDown={begin('size')}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
        role="separator"
        aria-label={`Resize ${label}`}
        className="absolute bottom-0 right-0 h-4 w-4 cursor-nwse-resize"
      >
        <span className="absolute bottom-1 right-1 h-2 w-2 border-b-2 border-r-2 border-fg/30" />
      </div>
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
      className="grid h-6 w-6 place-items-center rounded text-fg/50 transition-colors hover:bg-fg/10 hover:text-fg/80"
    >
      <Icon className="h-3.5 w-3.5" />
    </button>
  );
}
