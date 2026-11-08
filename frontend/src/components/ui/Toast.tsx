/**
 * Toast — transient notice surface (issue #29). One provider near the root, one
 * `useToast()` hook. Errors announce via role="alert", success/info via a polite
 * role="status" region; both regions stay mounted so screen readers pick up
 * insertions. Focus is never moved; Escape on a focused toast dismisses it.
 * Layer: zc.toast. Persistent/form-field errors stay inline — toasts are for
 * messages that are fine to lose after a few seconds.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

export type ToastKind = 'success' | 'info' | 'error';
interface ToastItem { id: number; kind: ToastKind; message: string; n: number }
interface ToastApi { success(message: string): void; info(message: string): void; error(message: string): void }

export const MAX_TOASTS = 3;
// Errors linger longer: they are the ones people need time to read.
export const TOAST_MS: Record<ToastKind, number> = { success: 4000, info: 4000, error: 8000 };

/** For non-React code (lib/*): window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: message })). */
export const NOTIFY_ERROR_EVENT = 'netgeo:notify-error';

const ToastContext = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error('useToast must be used inside <ToastProvider>');
  return api;
}

const STYLE: Record<ToastKind, { Icon: typeof Info; tone: string }> = {
  success: { Icon: CheckCircle2, tone: 'border-success/40 text-success' },
  info: { Icon: Info, tone: 'border-info/40 text-info' },
  error: { Icon: AlertTriangle, tone: 'border-danger/40 text-danger' },
};

function ToastCard({ item, onClose }: { item: ToastItem; onClose: (id: number) => void }) {
  const [paused, setPaused] = useState(false);
  const remaining = useRef(TOAST_MS[item.kind]);
  useEffect(() => {
    if (paused) return;
    const start = Date.now();
    const timer = setTimeout(() => onClose(item.id), remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current -= Date.now() - start; // resume from what is left after hover/focus ends
    };
  }, [paused, item.id, onClose]);

  const { Icon, tone } = STYLE[item.kind];
  return (
    <div
      data-toast={item.kind}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(item.id); } }}
      className={cn('glass-strong pointer-events-auto flex max-w-md items-start gap-2 rounded-xl border py-2 pl-3 pr-1 text-xs shadow-glass', tone)}
    >
      <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <p className="min-w-0 flex-1 py-0.5 leading-5 text-fg/90">{item.message}</p>
      <button
        type="button"
        onClick={() => onClose(item.id)}
        aria-label="Dismiss notification"
        className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-fg/50 hover:bg-fg/10 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/40"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => setItems((cur) => cur.filter((t) => t.id !== id)), []);
  const push = useCallback((kind: ToastKind, message: string) => {
    setItems((cur) => {
      const dup = cur.find((t) => t.kind === kind && t.message === message);
      // Identical message: keep one card, restart its timer (new `n` remounts it).
      if (dup) return cur.map((t) => (t === dup ? { ...t, n: t.n + 1 } : t));
      return [...cur, { id: nextId.current++, kind, message, n: 0 }].slice(-MAX_TOASTS);
    });
  }, []);
  useEffect(() => {
    const on = (e: Event) => push('error', String((e as CustomEvent).detail));
    window.addEventListener(NOTIFY_ERROR_EVENT, on);
    return () => window.removeEventListener(NOTIFY_ERROR_EVENT, on);
  }, [push]);
  const api = useMemo<ToastApi>(() => ({
    success: (m) => push('success', m),
    info: (m) => push('info', m),
    error: (m) => push('error', m),
  }), [push]);

  const card = (t: ToastItem) => <ToastCard key={`${t.id}:${t.n}`} item={t} onClose={dismiss} />;
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className={cn('pointer-events-none fixed left-1/2 top-16 flex w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 flex-col gap-2', zc.toast)}>
        <div role="status" aria-live="polite" className="flex flex-col gap-2">
          {items.filter((t) => t.kind !== 'error').map(card)}
        </div>
        <div role="alert" className="flex flex-col gap-2">
          {items.filter((t) => t.kind === 'error').map(card)}
        </div>
      </div>
    </ToastContext.Provider>
  );
}
