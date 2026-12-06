/**
 * LegendPopover — compact toggle in the bottom dock. Holds the cable legend and
 * the (not yet available) Group action so the dock keeps only primary tools.
 */
import { useEffect, useRef, useState } from 'react';
import { Group as GroupIcon, Info } from 'lucide-react';
import { topologyEdgeVisual } from '@/lib/topologyEdgeStyle';
import { cn } from '@/lib/cn';

const ENTRIES = [
  ['Copper', topologyEdgeVisual({ media: 'cat6a', linkType: 'copper' })],
  ['Fiber', topologyEdgeVisual({ media: 'mmf_om4', linkType: 'fiber' })],
  ['DAC/AOC', topologyEdgeVisual({ media: 'dac', linkType: 'copper' })],
  ['Coax', topologyEdgeVisual({ media: 'coax', linkType: 'copper' })],
  ['Wireless', topologyEdgeVisual({ linkType: 'wireless' })],
  ['Serial', topologyEdgeVisual({ media: 'serial', linkType: 'virtual' })],
  ['Unplanned (no cable type)', topologyEdgeVisual({ linkType: 'virtual' })],
] as const;

export function LegendPopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener('mousedown', onDown); window.removeEventListener('keydown', onKey); };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="true"
        title="Legend"
        className={cn(
          'flex items-center gap-1.5 rounded-full px-2.5 py-2 text-xs transition-colors',
          open ? 'bg-fg/12 text-fg' : 'text-fg/60 hover:bg-fg/8 hover:text-fg/90',
        )}
      >
        <Info className="h-4 w-4" />
        <span className="hidden lg:inline">Legend</span>
      </button>
      {open && (
        <div
          role="group"
          aria-label="Topology legend"
          className="glass-strong absolute bottom-full left-0 mb-2 w-48 space-y-1.5 rounded-lg border border-fg/10 p-3 text-xs text-fg/70 shadow-glass"
        >
          {ENTRIES.map(([label, v]) => (
            <div key={label} className="flex items-center gap-2">
              <svg width="24" height="8" aria-hidden="true">
                {v.zigzag
                  ? <polyline points="1,4 7,1 11,7 15,1 19,7 23,4" fill="none" stroke={v.stroke} strokeWidth={v.strokeWidth} opacity={v.opacity} />
                  : <line x1="1" y1="4" x2="23" y2="4" stroke={v.stroke} strokeWidth={v.strokeWidth} strokeDasharray={v.strokeDasharray} opacity={v.opacity} />}
                {v.rails && <line x1="1" y1="4" x2="23" y2="4" stroke="var(--ng-panel)" strokeWidth={2} />}
              </svg>
              {label}
            </div>
          ))}
          <div className="flex items-center gap-2"><span className="ml-1 h-2 w-2 rounded-full bg-success" />Port status</div>
          <button type="button" disabled title="Grouping is not available yet" className="mt-1 flex w-full cursor-not-allowed items-center gap-2 border-t border-fg/10 pt-2 text-fg/40">
            <GroupIcon className="h-3.5 w-3.5" />Group (not available yet)
          </button>
        </div>
      )}
    </div>
  );
}
