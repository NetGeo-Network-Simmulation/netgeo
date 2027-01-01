/**
 * DevicePicker — centered, searchable "Add device" modal (design §5.2).
 * Replaces the permanent NodePalette: opened by the floating [+ Add] button,
 * the `A` shortcut, double-click on empty canvas, or the command palette.
 * Shows recently-used devices first, then categories, with a live text filter.
 * Picking a device places it via the shared placeDevice() flow and closes.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Search, X } from 'lucide-react';
import { deviceCatalog, deviceByKey, deviceMatches, type DeviceTemplate } from '@/data/deviceCatalog';
import { NetworkDeviceIcon, networkIconKind } from '@/components/icons/NetworkDeviceIcon';
import { useTopoUiStore } from '@/store/topoUiStore';
import { useUiStore } from '@/store/uiStore';
import { placeDevice, packMatches, placePackDevice } from '@/lib/placeDevice';
import { useQuery } from '@tanstack/react-query';
import { deviceTypesApi } from '@/api/client';
import type { NodeKind } from '@/api/types';
import { zc } from '@/theme/z';
import { cn } from '@/lib/cn';

const RECENT_KEY = 'netgeo.recentDevices';

function loadRecent(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY);
    const arr = raw ? (JSON.parse(raw) as unknown) : [];
    return Array.isArray(arr) ? arr.filter((k) => typeof k === 'string' && k in deviceByKey).slice(0, 6) : [];
  } catch {
    return [];
  }
}

function pushRecent(key: string): void {
  const next = [key, ...loadRecent().filter((k) => k !== key)].slice(0, 6);
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch {
    /* localStorage unavailable — recents are a nicety, not load-bearing */
  }
}

export function DevicePicker() {
  const open = useUiStore((s) => s.activeModal === 'devicePicker');
  const pickerPos = useTopoUiStore((s) => s.pickerPos);
  const closePicker = useTopoUiStore((s) => s.closePicker);
  const projectId = useUiStore((s) => s.projectId);
  const [q, setQ] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const packsQ = useQuery({ queryKey: ['device-types'], queryFn: () => deviceTypesApi.list(), staleTime: Infinity, enabled: open });

  // Focus the search field whenever the modal opens; reset the query on close.
  useEffect(() => {
    if (open) {
      setQ('');
      // rAF so the input exists and isn't stolen by the opening keystroke.
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  const query = q.trim().toLowerCase();
  const recent = useMemo<DeviceTemplate[]>(
    // One entry per device label: two catalog keys can share a label (Core Router, Host/PC) (RC7 M12).
    () => (open ? loadRecent().map((k) => deviceByKey[k]).filter((d): d is DeviceTemplate => Boolean(d)).filter((d, i, all) => all.findIndex((x) => x.label === d.label) === i) : []),
    [open],
  );

  if (!open) return null;

  const pick = (d: DeviceTemplate) => {
    if (!projectId) return;
    pushRecent(d.key);
    placeDevice(projectId, d.key, pickerPos ?? undefined);
    closePicker();
  };

  const packHits = (packsQ.data ?? []).filter((dt) => dt.vendor && packMatches(dt, q)).slice(0, 12);
  const showRecent = !query && recent.length > 0;
  const matches = (d: DeviceTemplate) => deviceMatches(d, query);

  return (
    <div
      className={cn('fixed inset-0 grid place-items-start justify-center pt-[12vh]', zc.modal)}
      role="dialog"
      aria-modal="true"
      aria-label="Add device"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) closePicker();
      }}
    >
      {/* Scrim */}
      <div className="absolute inset-0 bg-recess/50 backdrop-blur-sm" aria-hidden />

      <div className="glass-strong relative z-10 flex max-h-[70vh] w-[min(560px,92vw)] flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg animate-scale-in">
        {/* Search */}
        <div className="flex items-center gap-2 border-b border-fg/10 p-3">
          <label className="ng-field flex h-9 min-w-0 flex-1 items-center gap-2 rounded-lg border border-fg/10 bg-fg/5 px-2.5">
          <Search className="h-4 w-4 shrink-0 text-fg/40" aria-hidden />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') closePicker();
              if (e.key === 'Enter') {
                const first = deviceCatalog.flatMap((g) => g.devices).find(matches);
                if (first) pick(first);
                else if (packHits[0] && projectId) { placePackDevice(projectId, packHits[0], pickerPos ?? undefined); closePicker(); }
              }
            }}
            placeholder="Search devices, templates, vendors…"
            aria-label="Search devices"
            className="w-full bg-transparent text-sm text-fg/90 placeholder:text-fg/40 outline-none"
          />
          </label>
          <button
            onClick={closePicker}
            aria-label="Close"
            className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-fg/45 hover:bg-fg/10 hover:text-fg/80"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="ng-scroll flex-1 space-y-4 overflow-auto px-3 py-3">
          {/* Recent */}
          {showRecent && (
            <section>
              <h3 className="mb-1.5 px-0.5 text-[11px] font-medium text-fg/50">Recent</h3>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {recent.map((d) => (
                  <DeviceButton key={`r-${d.key}`} device={d} onPick={pick} />
                ))}
              </div>
            </section>
          )}

          {/* Categories */}
          {deviceCatalog.map((group) => {
            // A device listed under Recent is not repeated below it.
            const devices = group.devices.filter(matches).filter((d) => !showRecent || !recent.some((r) => r.label === d.label));
            if (devices.length === 0) return null;
            return (
              <section key={group.category}>
                <h3 className="mb-1.5 px-0.5 text-[11px] font-medium text-fg/50">
                  {group.category}
                </h3>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {devices.map((d) => (
                    <DeviceButton key={d.key} device={d} onPick={pick} />
                  ))}
                </div>
              </section>
            );
          })}

          {packHits.length > 0 && (
            <section>
              <h3 className="mb-1.5 px-0.5 text-[11px] font-medium text-fg/50">Vendor catalog</h3>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {packHits.map((dt) => (
                  <button
                    key={dt.id}
                    onClick={() => { if (projectId) { placePackDevice(projectId, dt, pickerPos ?? undefined); closePicker(); } }}
                    title={`${dt.name}${dt.sku ? `, ${dt.sku}` : ''}`}
                    className="flex items-center gap-2.5 rounded-lg border border-fg/10 bg-fg/5 p-2.5 text-left text-xs transition-all duration-fast hover:border-fg/20 hover:bg-fg/10"
                  >
                    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-fg/5 text-fg/80">
                      <NetworkDeviceIcon kind={networkIconKind({ kind: (dt.icon ?? 'switch') as NodeKind, name: dt.name, device_type_id: dt.id })} className="h-7 w-7" size={28} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-2 break-words font-medium text-fg/90">{dt.name}</span>
                      <span className="block truncate text-[10px] text-fg/40">{dt.vendor}{dt.sku ? `, ${dt.sku}` : ''}</span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {query && packHits.length === 0 && deviceCatalog.every((g) => g.devices.every((d) => !matches(d))) && (
            <p className="px-1 py-6 text-center text-sm text-fg/40">No device matches “{q}”.</p>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-fg/10 px-3.5 py-2 text-[11px] text-fg/45">
          <span>Enter to add the first match, Esc to close</span>
          <button onClick={() => useUiStore.getState().openModal('deviceLibrary')} className="shrink-0 rounded font-medium text-fg/75 underline-offset-2 hover:text-fg hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60">
            Not sure which one? Open the device library
          </button>
        </div>
      </div>
    </div>
  );
}

function DeviceButton({ device, onPick }: { device: DeviceTemplate; onPick: (d: DeviceTemplate) => void }) {
  // Same monochrome v3 drawing the canvas uses, in theme tokens (no per-kind colour tiles).
  const icon = networkIconKind({ kind: device.kind, name: device.label, device_type_id: null });
  return (
    <button
      onClick={() => onPick(device)}
      title={device.description}
      className={cn(
        'flex items-center gap-2.5 rounded-lg border border-fg/10 bg-fg/5 px-2.5 py-2 text-left',
        'transition-all duration-fast hover:border-fg/20 hover:bg-fg/10 active:scale-[0.98]',
      )}
    >
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-fg/5 text-fg/80">
        <NetworkDeviceIcon kind={icon} className="h-7 w-7" size={28} />
      </span>
      <span className="min-w-0 flex-1">
        <span title={device.label} className="block truncate text-xs font-medium text-fg/90">{device.label}</span>
        <span className="block truncate text-[10px] text-fg/40">
          {device.defaultNos.toUpperCase()}, {device.kind}
        </span>
      </span>
    </button>
  );
}
