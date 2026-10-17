import { useEffect, useRef } from 'react';
import { AlertTriangle, Server, X } from 'lucide-react';
import type { AutoRackPreview } from '@/lib/autoRack';

export function AutoRackPreviewDialog({
  preview,
  busy,
  onConfirm,
  onClose,
}: {
  preview: AutoRackPreview;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const confirmRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    confirmRef.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && !busy) onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  return (
    <div className="absolute inset-0 z-50 grid place-items-center bg-recess/70 p-6 backdrop-blur-sm" role="presentation">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="auto-rack-title"
        className="glass-strong flex max-h-[80vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-fg/15 shadow-glass-lg"
      >
        <header className="flex items-start justify-between gap-4 border-b border-fg/10 px-5 py-4">
          <div>
            <h2 id="auto-rack-title" className="flex items-center gap-2 text-base font-semibold text-fg"><Server className="size-4 text-accent" />Auto-rack preview</h2>
            <p className="mt-1 text-xs text-fg/55">Deterministic role/RU placement, balanced by current and projected maximum watts/BTU. No facility capacity ceiling is exposed by the API.</p>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close auto-rack preview" className="grid size-11 shrink-0 place-items-center rounded-lg text-fg/55 hover:bg-fg/10 hover:text-fg disabled:opacity-40"><X className="size-4" /></button>
        </header>
        <div className="ng-scroll min-h-0 flex-1 overflow-y-auto p-5">
          <div className="grid gap-3 sm:grid-cols-2">
            {preview.racks.map((rack) => (
              <div key={rack.rackId} className="rounded-xl border border-fg/10 bg-recess/30 p-3">
                <p className="text-xs font-medium text-fg/85">{rack.rackName}</p>
                <p className="mt-1 text-[11px] tabular-nums text-fg/55">{rack.currentWatts} W → {rack.projectedWatts} W · {rack.projectedBtuH} BTU/h</p>
              </div>
            ))}
          </div>
          <div className="mt-4 overflow-hidden rounded-xl border border-fg/10">
            {preview.placements.length === 0 ? (
              <p className="p-4 text-sm text-fg/55">No rack-mountable unplaced devices fit the racks in this site.</p>
            ) : preview.placements.map((item) => (
              <div key={item.nodeId} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-fg/8 px-4 py-3 text-xs last:border-0">
                <span className="min-w-32 flex-1 font-medium text-fg/85">{item.nodeName}</span>
                <span className="text-fg/55">{item.role}</span>
                <span className="tabular-nums text-fg/70">{item.rackName} · U{item.ruStart}{item.ruSpan > 1 ? `–${item.ruStart + item.ruSpan - 1}` : ''}</span>
                <span className="tabular-nums text-fg/45">{item.maxWatts == null ? 'power unknown' : `${item.maxWatts} W max`}</span>
              </div>
            ))}
          </div>
          {preview.skipped.length > 0 && (
            <details className="mt-4 rounded-xl border border-warning/25 bg-warning/5 p-3 text-xs text-fg/65">
              <summary className="flex cursor-pointer items-center gap-1.5 text-warning"><AlertTriangle className="size-3.5" />{preview.skipped.length} device{preview.skipped.length === 1 ? '' : 's'} skipped</summary>
              <ul className="mt-2 space-y-1 pl-5">{preview.skipped.map((item) => <li key={item.nodeId} className="list-disc">{item.nodeName}: {item.reason}</li>)}</ul>
            </details>
          )}
        </div>
        <footer className="flex justify-end gap-2 border-t border-fg/10 px-5 py-4">
          <button type="button" onClick={onClose} disabled={busy} className="min-h-11 rounded-lg px-4 text-sm text-fg/65 hover:bg-fg/10 disabled:opacity-40">Cancel</button>
          <button ref={confirmRef} type="button" onClick={onConfirm} disabled={busy || preview.placements.length === 0} className="min-h-11 rounded-lg bg-accent px-4 text-sm font-medium text-accent-fg hover:bg-accent/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 disabled:cursor-not-allowed disabled:opacity-40">{busy ? 'Applying…' : `Place ${preview.placements.length} devices`}</button>
        </footer>
      </section>
    </div>
  );
}
