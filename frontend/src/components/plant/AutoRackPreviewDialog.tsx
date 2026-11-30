import { useEffect, useRef } from 'react';
import { AlertTriangle, Server, X } from 'lucide-react';
import type { AutoRackPreview } from '@/api/client';

const span = (start: number, count: number) => `U${start}${count > 1 ? `–${start + count - 1}` : ''}`;

export function AutoRackPreviewDialog({
  preview,
  notice,
  busy,
  typeOf,
  onConfirm,
  onClose,
}: {
  preview: AutoRackPreview;
  /** Why the previous confirm was refused (stale revision, invalid placement). */
  notice?: string | null;
  busy: boolean;
  /** Device type word for a node (shared Inspector helper); falls back to the plan's role. */
  typeOf?: (nodeId: string) => string | undefined;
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

  const names = new Map(preview.placements.map((item) => [item.node_id, item.name]));
  const count = preview.placements.length;
  const unknown = new Set(preview.unknown_power);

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
            <h2 id="auto-rack-title" className="flex items-center gap-2 text-base font-semibold text-fg"><Server className="size-4 text-fg" />Auto-rack preview</h2>
            <p className="mt-1 text-xs text-fg/55">Planned by the server: role, then RU size, into the first rack with free RU and power/heat headroom. Nothing changes until you confirm.</p>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close auto-rack preview" className="grid size-11 shrink-0 place-items-center rounded-lg text-fg/55 hover:bg-fg/10 hover:text-fg disabled:opacity-40"><X className="size-4" /></button>
        </header>
        <div className="ng-scroll min-h-0 flex-1 overflow-y-auto p-5">
          {notice && (
            <p role="alert" className="mb-4 flex items-start gap-2 rounded-xl border border-warning/30 bg-warning/10 p-3 text-xs text-fg/80">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-warning" aria-hidden />{notice}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            {preview.racks.map((rack) => (
              <div key={rack.rack_id} className="rounded-xl border border-fg/10 bg-recess/30 p-3">
                <p className="text-xs font-medium text-fg/85">{rack.name}</p>
                <p className="mt-1 text-[11px] tabular-nums text-fg/55">
                  {rack.ru_used}/{rack.ru_height} RU after placement, {rack.power_w > 0
                    ? `${rack.power_w} W counted`
                    : preview.placements.some((item) => item.rack_id === rack.rack_id && unknown.has(item.node_id))
                      ? 'no verified load counted'
                      : '0 W counted'}{rack.power_capacity_w != null ? ` of ${rack.power_capacity_w} W` : ''}
                  {rack.heat_capacity_w != null ? `, heat ceiling ${rack.heat_capacity_w} W` : ''}
                </p>
              </div>
            ))}
          </div>
          <div className="mt-4 overflow-hidden rounded-xl border border-fg/10" aria-label="Planned placements">
            {count === 0 ? (
              <p className="p-4 text-sm text-fg/55">No unplaced device can be racked right now. See the reasons below.</p>
            ) : preview.placements.map((item) => (
              <div key={item.node_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-fg/8 px-4 py-3 text-xs last:border-0">
                <span className="min-w-32 flex-1 font-medium text-fg/85">{item.name}</span>
                <span className="text-fg/55">{typeOf?.(item.node_id) ?? item.kind}</span>
                <span className="tabular-nums text-fg/70">{item.rack}, {span(item.ru_start, item.ru_span)}</span>
                <span className="tabular-nums text-fg/45">
                  {item.watts > 0
                    ? `${item.watts} W`
                    : item.power_w != null
                      ? `${item.power_w} W (${item.power_status ?? 'unverified'})`
                      : item.power_status === 'not-published' ? 'power not published' : 'power unknown (not counted)'}
                </span>
              </div>
            ))}
          </div>
          {preview.rejected.length > 0 && (
            <section className="mt-4 rounded-xl border border-warning/25 bg-warning/5 p-3 text-xs text-fg/70" aria-label="Rejected devices">
              <h3 className="flex items-center gap-1.5 font-medium text-warning"><AlertTriangle className="size-3.5" aria-hidden />{preview.rejected.length} device{preview.rejected.length === 1 ? '' : 's'} not placed</h3>
              <ul className="mt-2 space-y-1 pl-5">{preview.rejected.map((item) => <li key={item.node_id} className="list-disc"><span className="font-medium text-fg/85">{item.name}</span>: {item.message}</li>)}</ul>
            </section>
          )}
          {preview.capacity_violations.length > 0 && (
            <section className="mt-4 rounded-xl border border-danger/25 bg-danger/5 p-3 text-xs text-fg/70" aria-label="Capacity violations">
              <h3 className="flex items-center gap-1.5 font-medium text-danger"><AlertTriangle className="size-3.5" aria-hidden />Capacity ceilings</h3>
              <ul className="mt-2 space-y-1 pl-5">{preview.capacity_violations.map((item, index) => (
                <li key={`${item.rack_id}-${item.kind}-${item.node_id ?? 'rack'}-${index}`} className="list-disc">
                  {item.rack}: {item.node_id
                    ? `${names.get(item.node_id) ?? 'a device'} would raise ${item.kind} load to ${item.projected_w} W, over the ${item.capacity_w} W ceiling`
                    : `already at ${item.projected_w} W, over its ${item.capacity_w} W ${item.kind} ceiling`}.
                </li>
              ))}</ul>
            </section>
          )}
          {preview.unknown_power.length > 0 && (
            <p className="mt-4 text-xs text-fg/55">
              Power is unknown or unverified for {preview.unknown_power.map((id) => names.get(id) ?? id).join(', ')}; it is not counted toward the totals above.
            </p>
          )}
        </div>
        <footer className="flex justify-end gap-2 border-t border-fg/10 px-5 py-4">
          <button type="button" onClick={onClose} disabled={busy} className="min-h-11 rounded-lg px-4 text-sm text-fg/65 hover:bg-fg/10 disabled:opacity-40">Cancel</button>
          <button ref={confirmRef} type="button" onClick={onConfirm} disabled={busy || count === 0} className="min-h-11 rounded-lg bg-accent px-4 text-sm font-medium text-accent-fg hover:bg-accent/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60 disabled:cursor-not-allowed disabled:opacity-40">{busy ? 'Applying…' : `Place ${count} device${count === 1 ? '' : 's'}`}</button>
        </footer>
      </section>
    </div>
  );
}
