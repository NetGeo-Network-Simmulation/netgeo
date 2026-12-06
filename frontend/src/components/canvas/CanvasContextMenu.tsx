/**
 * Right-click menu of the topology canvas (RC24 T-01): on a device, a link or the empty canvas. Items are plain
 * callbacks owned by TopologyCanvas, so every action runs the same path as its shortcut (and its undo step).
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { zc } from '@/theme/z';
import { cn } from '@/lib/cn';

export interface CanvasMenuItem {
  label: string;
  hint?: string;
  onSelect: () => void;
  disabled?: boolean;
  danger?: boolean;
}
export interface CanvasMenu {
  x: number;
  y: number;
  title?: string;
  items: CanvasMenuItem[];
}

export function CanvasContextMenu({ menu, onClose }: { menu: CanvasMenu; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: menu.x, top: menu.y });
  // Keep the whole menu inside the canvas (a right-click near the right/bottom edge opens it up/left).
  useLayoutEffect(() => {
    const el = ref.current, box = el?.offsetParent?.getBoundingClientRect();
    if (!el || !box) return;
    setPos({
      left: Math.max(4, Math.min(menu.x, box.width - el.offsetWidth - 4)),
      top: Math.max(4, Math.min(menu.y, box.height - el.offsetHeight - 4)),
    });
    el.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus();
  }, [menu]);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) onClose(); };
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopImmediatePropagation(); onClose(); return; }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      const items = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []);
      const i = items.indexOf(document.activeElement as HTMLButtonElement);
      items[(i + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length]?.focus();
    };
    window.addEventListener('pointerdown', away, true);
    window.addEventListener('keydown', key, true);
    window.addEventListener('blur', onClose);
    return () => {
      window.removeEventListener('pointerdown', away, true);
      window.removeEventListener('keydown', key, true);
      window.removeEventListener('blur', onClose);
    };
  }, [onClose]);
  return (
    <div
      ref={ref}
      role="menu"
      aria-label={menu.title ?? 'Canvas actions'}
      onContextMenu={(e) => e.preventDefault()}
      style={pos}
      className={cn('glass-strong absolute min-w-[13rem] rounded-lg border border-fg/15 py-1 text-xs shadow-glass-lg', zc.popover)}
    >
      {menu.title && <p className="truncate px-3 pb-1 pt-0.5 text-[11px] font-medium text-fg/70">{menu.title}</p>}
      {menu.items.map((item) => (
        <button
          key={item.label}
          type="button"
          role="menuitem"
          disabled={item.disabled}
          onClick={() => { onClose(); item.onSelect(); }}
          className={cn(
            'flex w-full items-center justify-between gap-4 px-3 py-1.5 text-left outline-none hover:bg-fg/10 focus-visible:bg-fg/10 disabled:pointer-events-none disabled:opacity-40',
            item.danger ? 'text-danger' : 'text-fg/90',
          )}
        >
          <span>{item.label}</span>
          {item.hint && <kbd className="font-sans text-[11px] text-fg/60">{item.hint}</kbd>}
        </button>
      ))}
    </div>
  );
}
