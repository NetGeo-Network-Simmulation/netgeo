/**
 * Popover — header/menu dropdowns portalled to <body> with fixed coordinates, the same layer trick as
 * Select. In-place `absolute z-400` menus under a `.glass-strong` header are trapped in the header's
 * backdrop-filter stacking context, so they paint but clicks land on the canvas (RC12 UI-01).
 * Owns outside-click + Escape close so portalled content never trips a parent's `contains` check.
 */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

export function Popover({ anchorRef, onClose, children, className, role }: {
  anchorRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  children: ReactNode;
  className?: string;
  role?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; right: number } | null>(null);
  useLayoutEffect(() => {
    const place = () => {
      const r = anchorRef.current?.getBoundingClientRect();
      if (r) setPos({ top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) });
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [anchorRef]);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!ref.current?.contains(t) && !anchorRef.current?.contains(t)) onClose();
    };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', down);
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('mousedown', down); document.removeEventListener('keydown', key); };
  }, [anchorRef, onClose]);
  return createPortal(
    <div
      ref={ref}
      role={role}
      style={pos ? { top: pos.top, right: pos.right } : { visibility: 'hidden' }}
      className={cn('panel fixed max-w-[calc(100vw-16px)] overflow-hidden rounded-lg border border-fg/15 shadow-glass-lg animate-fade-in', zc.toast, className)}
    >
      {children}
    </div>,
    document.body,
  );
}
