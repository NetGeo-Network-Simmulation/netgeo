/**
 * PlantToolbar: the left tool column of the Physical Plant view, the same vertical icon dock as MapToolbar. Tools and panels are one
 * click; settings that need a form or a list open beside the dock.
 */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { createLucideIcon, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/cn';
import { RAIL_BOTTOM_CLEAR, RAIL_TOP_CLEAR } from '@/theme/shell';

/** A rack seen from the front: units with their status lamps. */
export const RackFrontIcon = createLucideIcon('RackFront', [
  ['rect', { x: '4', y: '2', width: '16', height: '20', rx: '2', key: 'case' }],
  ['path', { d: 'M4 9h16M4 15h16', key: 'units' }],
  ['path', { d: 'M8 5.5h.01M8 12h.01M8 18.5h.01M12 5.5h4M12 12h4M12 18.5h4', key: 'lamps' }],
]);
/** The same rack from behind: sockets and the leads that hang from them. */
export const RackBackIcon = createLucideIcon('RackBack', [
  ['rect', { x: '4', y: '2', width: '16', height: '20', rx: '2', key: 'case' }],
  ['circle', { cx: '8.5', cy: '7', r: '1.5', key: 'a' }],
  ['circle', { cx: '15.5', cy: '7', r: '1.5', key: 'b' }],
  ['path', { d: 'M8.5 8.5V13a3 3 0 0 0 3 3h.5v6M15.5 8.5V12a4 4 0 0 1-3.5 4', key: 'leads' }],
]);

export interface PlantTool {
  id: string;
  icon: LucideIcon;
  label: string;
  /** Longer explanation for the tooltip. */
  hint?: string;
  active?: boolean;
  disabled?: boolean;
  /** Small count on the icon. */
  badge?: number;
  onClick?: () => void;
  /** Opens beside the dock instead of acting at once. */
  flyout?: ReactNode;
  /** Id of the panel this button opens. */
  controls?: string;
}

export function PlantToolbar({ groups, style }: { groups: PlantTool[][]; style: CSSProperties }) {
  const [open, setOpen] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      const t = e.target as Element | null;
      // a dropdown opened from the flyout is drawn outside it
      if (t && !root.current?.contains(t) && !t.closest('[role="listbox"],[data-select-popover]')) setOpen(null);
    };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(null); };
    window.addEventListener('pointerdown', away, true);
    window.addEventListener('keydown', esc);
    return () => { window.removeEventListener('pointerdown', away, true); window.removeEventListener('keydown', esc); };
  }, [open]);

  return (
    <div ref={root} className={cn('pointer-events-none absolute z-20 flex flex-col justify-center', RAIL_TOP_CLEAR, RAIL_BOTTOM_CLEAR)} style={style} role="toolbar" aria-orientation="vertical" aria-label="Physical plant tools">
      <div className="glass-strong pointer-events-auto flex flex-col gap-px rounded-xl border border-fg/15 p-1.5 shadow-glass-lg">
        {groups.map((tools, g) => (
          <div key={g} className={cn('flex flex-col gap-px', g > 0 && 'mt-0.5 border-t border-fg/10 pt-1')}>
            {tools.map((t) => {
              const shown = open === t.id;
              return (
                <div key={t.id} className="group relative">
                  <button
                    type="button"
                    aria-label={t.label}
                    aria-pressed={t.flyout || t.controls ? undefined : t.active}
                    aria-expanded={t.flyout ? shown : t.controls ? !!t.active : undefined}
                    aria-controls={t.controls}
                    disabled={t.disabled}
                    onClick={() => { setOpen(t.flyout && !shown ? t.id : null); t.onClick?.(); }}
                    className={cn(
                      'relative grid h-9 w-10 place-items-center rounded-lg transition-all duration-fast focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/70',
                      t.disabled ? 'cursor-not-allowed text-fg/20' : t.active || shown ? 'bg-fg/15 text-fg shadow-lg' : 'text-fg/50 hover:bg-fg/10 hover:text-fg',
                    )}
                  >
                    <t.icon className="h-5 w-5" aria-hidden />
                    {!!t.badge && <span className="absolute right-0.5 top-0.5 min-w-4 rounded-full border border-hairline bg-panel-2 px-1 text-center text-[9px] font-semibold leading-4 text-fg">{t.badge}</span>}
                  </button>
                  {!open && (
                    <span role="tooltip" className="pointer-events-none absolute left-[calc(100%+10px)] top-1/2 w-max max-w-60 -translate-y-1/2 rounded-md border border-hairline bg-panel-2 px-2 py-1 text-[11px] text-fg opacity-0 shadow-glass transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
                      {t.label}{t.hint && <span className="block text-fg/60">{t.hint}</span>}
                    </span>
                  )}
                  {shown && (
                    <div className={cn('absolute left-[calc(100%+10px)] w-60', g === groups.length - 1 ? 'bottom-0' : 'top-0')}>
                      <div className="glass-strong grid gap-2 rounded-lg border border-fg/15 p-2.5 shadow-glass-lg" role="group" aria-label={t.label}>
                        <p className="text-[11px] font-medium text-fg/70">{t.label}</p>
                        {t.flyout}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

/** One row of a flyout list. */
export function FlyoutItem({ icon: Icon, label, active, onClick, title, disabled }: { icon?: LucideIcon; label: string; active?: boolean; onClick: () => void; title?: string; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} title={title} disabled={disabled} aria-pressed={active}
      className={cn('flex items-center gap-2 whitespace-nowrap rounded-md px-2 py-1.5 text-left text-xs transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/70 disabled:cursor-not-allowed disabled:opacity-40',
        active ? 'bg-fg/15 text-fg' : 'text-fg/60 hover:bg-fg/10 hover:text-fg')}>
      {Icon && <Icon className="h-4 w-4 shrink-0" aria-hidden />} {label}
    </button>
  );
}
