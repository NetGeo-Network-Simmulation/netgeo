import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { AlertTriangle, Boxes, Loader2, Search, Trash2 } from 'lucide-react';
import { devicePacksApi, deviceTypesApi, modulesApi, type ApiError, type DevicePack, type DeviceSlot, type DeviceType, type ModuleType } from '@/api/client';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { Select } from '@/components/ui/Select';
import { cn } from '@/lib/cn';
import { DevicePreview3D } from './DevicePreview3D';

const ROW_HEIGHT = 64;
const LIST_HEIGHT = 392;
const OVERSCAN = 4;
type Placement = 'all' | 'indoor' | 'outdoor';
type DetailTab = 'details' | 'modules';
type ModuleWithHosts = ModuleType & { compatible_hosts?: string[]; incompatible_hosts?: string[] };
type ScopedProvenance = { scope?: string; source: string; note?: string };

function packFor(device: DeviceType, packs: DevicePack[]): DevicePack | undefined {
  return packs.find((pack) => pack.id === device.id.split(':', 1)[0]);
}

export function devicePlacement(device: DeviceType): Exclude<Placement, 'all'> {
  const form = device.physical?.form_factor?.toLowerCase() ?? '';
  return /outdoor|pole|mast|strand|radio/.test(form) ? 'outdoor' : 'indoor';
}

export function evidenceTier(device: DeviceType, pack?: DevicePack): 'V' | 'Mixed' | 'Unverified' | 'Core' {
  const statuses = Object.values(device.power_provenance ?? {});
  const scoped = (pack?.provenance as ScopedProvenance[] | undefined)?.filter((item) => item.scope === device.id.split(':').slice(1).join(':')) ?? [];
  const notes = scoped.map((item) => item.note ?? '').join(' ');
  const unverified = statuses.includes('UNVERIFIED') || /UNVERIFIED/i.test(notes);
  const verified = statuses.some((status) => status.startsWith('V')) || /(^|[.;]\s*)V(?:\(2nd\))?\b/.test(notes);
  if (verified && unverified) return 'Mixed';
  if (verified) return 'V';
  if (unverified) return 'Unverified';
  return device.id.includes(':') ? 'Mixed' : 'Core';
}

function isEos(device: DeviceType, pack?: DevicePack): boolean {
  const localId = device.id.split(':').slice(1).join(':');
  const scoped = (pack?.provenance as ScopedProvenance[] | undefined)?.filter((item) => item.scope === localId).map((item) => item.note ?? '').join(' ') ?? '';
  return /\b(?:end[- ]of[- ]sale|EoS|EOL)\b/i.test(`${device.description} ${scoped}`);
}

function trademarkPending(device: DeviceType, pack?: DevicePack): boolean {
  if (!pack?.assets) return false;
  if (device.chassis_asset && pack.assets[device.chassis_asset]?.trademark_pending) return true;
  const localId = device.id.split(':').slice(1).join(':');
  return Object.entries(pack.assets).some(([key, asset]) => asset.trademark_pending && (key === `chassis-${localId}` || key.endsWith(localId)));
}

function hostMatches(ref: string, device: DeviceType): boolean {
  if (ref === '*') return true;
  const [kind, value] = ref.split(':', 2);
  if (kind === 'device') return value === device.id || value === device.id.split(':').at(-1);
  if (kind === 'vendor') return value?.toLowerCase() === device.vendor?.toLowerCase();
  if (kind === 'slot_type') return !!device.slots?.some((slot) => slot.slot_type === value);
  return false;
}

export function compatibleModules(device: DeviceType, slot: DeviceSlot, modules: ModuleType[]): ModuleType[] {
  const widths = { half: 1, full: 2, double: 4 } as const;
  return modules.filter((raw) => {
    const module = raw as ModuleWithHosts;
    if (!slot.accepts.includes(module.category)) return false;
    if (module.form_factor && slot.form_factor && module.form_factor.toLowerCase() !== slot.form_factor.toLowerCase()) return false;
    if (widths[module.width as keyof typeof widths] > widths[slot.width ?? 'full']) return false;
    if (module.lanes && slot.lanes && module.lanes > slot.lanes) return false;
    if (module.incompatible_hosts?.some((ref) => hostMatches(ref, device))) return false;
    return !module.compatible_hosts?.length || module.compatible_hosts.some((ref) => hostMatches(ref, device));
  });
}

function Badge({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: 'neutral' | 'good' | 'warn' | 'danger' }) {
  return <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-semibold', tone === 'good' && 'border-success/30 bg-success/10 text-success', tone === 'warn' && 'border-warning/30 bg-warning/10 text-warning', tone === 'danger' && 'border-danger/30 bg-danger/10 text-danger', tone === 'neutral' && 'border-fg/15 bg-fg/5 text-fg/55')}>{children}</span>;
}

export function DeviceLibraryBrowser({ types, isLoading, isError, error, onChanged }: { types: DeviceType[] | undefined; isLoading: boolean; isError: boolean; error: ApiError | null; onChanged: () => void }) {
  const [query, setQuery] = useState('');
  const [vendor, setVendor] = useState('all');
  const [category, setCategory] = useState('all');
  const [placement, setPlacement] = useState<Placement>('all');
  const [selectedId, setSelectedId] = useState('');
  const [scrollTop, setScrollTop] = useState(0);
  const [detailTab, setDetailTab] = useState<DetailTab>('details');
  const [confirmRemove, setConfirmRemove] = useState<DeviceType | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const packs = useQuery({ queryKey: ['device-packs'], queryFn: devicePacksApi.list, staleTime: 30_000 });
  const modules = useQuery({ queryKey: ['module-types'], queryFn: () => modulesApi.list(), staleTime: Infinity });
  const all = types ?? [];
  const vendors = useMemo(() => [...new Set(all.map((item) => item.vendor).filter((item): item is string => !!item))].sort(), [all]);
  const categories = useMemo(() => [...new Set(all.map((item) => item.category))].sort(), [all]);
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return all.filter((item) => (!needle || `${item.name} ${item.vendor ?? ''} ${item.id}`.toLowerCase().includes(needle))
      && (vendor === 'all' || item.vendor === vendor)
      && (category === 'all' || item.category === category)
      && (placement === 'all' || devicePlacement(item) === placement));
  }, [all, category, placement, query, vendor]);
  const selected = filtered.find((item) => item.id === selectedId) ?? filtered[0];
  const selectedPack = selected ? packFor(selected, packs.data ?? []) : undefined;

  useEffect(() => {
    if (selected && selected.id !== selectedId) setSelectedId(selected.id);
  }, [selected, selectedId]);

  const remove = useMutation({
    mutationFn: (id: string) => deviceTypesApi.remove(id),
    onSuccess: onChanged,
  });
  const start = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
  const end = Math.min(filtered.length, Math.ceil((scrollTop + LIST_HEIGHT) / ROW_HEIGHT) + OVERSCAN);
  const visible = filtered.slice(start, end);
  const selectIndex = (next: number) => {
    const item = filtered[Math.max(0, Math.min(filtered.length - 1, next))];
    if (!item) return;
    setSelectedId(item.id);
    listRef.current?.scrollTo?.({ top: Math.max(0, filtered.indexOf(item) * ROW_HEIGHT - ROW_HEIGHT), behavior: 'smooth' });
  };

  if (isLoading) return <div className="grid h-full place-items-center text-fg/45"><div className="text-center"><Loader2 className="mx-auto h-6 w-6 animate-spin" /><p className="mt-2 text-xs">Loading device libraryâ€¦</p></div></div>;
  if (isError) return <div className="grid h-full place-items-center text-center text-danger"><div><AlertTriangle className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">Couldnâ€™t load device types.</p><p className="mt-1 text-xs text-fg/45">{error?.message ?? 'Check your connection and try again.'}</p></div></div>;
  if (!all.length) return <div className="grid h-full place-items-center text-fg/45"><div className="text-center"><Boxes className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">No device types yet.</p></div></div>;

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(430px,0.95fr)_minmax(0,1.05fr)] gap-4 max-[1279px]:grid-cols-[minmax(380px,0.9fr)_minmax(0,1.1fr)]">
      <section className="flex min-h-0 flex-col rounded-xl border border-fg/10 bg-recess/15" aria-label="Device catalogue">
        <div className="space-y-2 border-b border-fg/10 p-3">
          <label className="relative block">
            <span className="sr-only">Search devices</span><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-fg/35" />
            <input value={query} onChange={(event) => { setQuery(event.target.value); setScrollTop(0); }} placeholder="Search SKU, vendor, or modelâ€¦" className="h-9 w-full rounded-lg border border-fg/10 bg-recess/35 pl-9 pr-3 text-sm text-fg outline-none placeholder:text-fg/35 focus:border-accent" />
          </label>
          <div className="grid grid-cols-3 gap-2">
            <Select aria-label="Vendor" value={vendor} onChange={setVendor} options={[{ value: 'all', label: 'All vendors' }, ...vendors.map((value) => ({ value, label: value }))]} className="w-full" />
            <Select aria-label="Category" value={category} onChange={setCategory} options={[{ value: 'all', label: 'All categories' }, ...categories.map((value) => ({ value, label: value }))]} className="w-full" />
            <Select aria-label="Placement" value={placement} onChange={(value) => setPlacement(value as Placement)} options={[{ value: 'all', label: 'Any placement' }, { value: 'indoor', label: 'Indoor' }, { value: 'outdoor', label: 'Outdoor' }]} className="w-full" />
          </div>
          <p className="text-[10px] font-medium uppercase tracking-wider text-fg/40">{filtered.length} of {all.length} SKUs</p>
        </div>
        {filtered.length ? (
          <div ref={listRef} role="listbox" aria-label="Device SKUs" tabIndex={0} aria-activedescendant={selected ? `device-${selected.id}` : undefined} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)} onKeyDown={(event) => {
            const index = selected ? filtered.indexOf(selected) : 0;
            if (event.key === 'ArrowDown') { event.preventDefault(); selectIndex(index + 1); }
            if (event.key === 'ArrowUp') { event.preventDefault(); selectIndex(index - 1); }
            if (event.key === 'Home') { event.preventDefault(); selectIndex(0); }
            if (event.key === 'End') { event.preventDefault(); selectIndex(filtered.length - 1); }
          }} className="ng-scroll min-h-0 flex-1 overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent" style={{ height: LIST_HEIGHT }}>
            <div className="relative" style={{ height: filtered.length * ROW_HEIGHT }}>
              {visible.map((item, offset) => <button key={item.id} id={`device-${item.id}`} role="option" aria-selected={item.id === selected?.id} onClick={() => setSelectedId(item.id)} className={cn('absolute left-0 flex w-full items-center gap-3 border-b border-fg/8 px-3 text-left transition-colors hover:bg-fg/5', item.id === selected?.id && 'bg-accent/10')} style={{ height: ROW_HEIGHT, top: (start + offset) * ROW_HEIGHT }}>
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-fg/8 text-xs font-bold uppercase text-fg/60">{(item.vendor ?? item.name).slice(0, 2)}</span>
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-fg/90">{item.name}</span><span className="block truncate text-[11px] text-fg/40">{item.vendor ?? 'NetGeo'} Â· {item.category} Â· {devicePlacement(item)}</span></span>
              </button>)}
            </div>
          </div>
        ) : <div className="grid flex-1 place-items-center px-6 text-center text-fg/45"><div><Search className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">No matching devices</p><button onClick={() => { setQuery(''); setVendor('all'); setCategory('all'); setPlacement('all'); }} className="mt-2 text-xs font-medium text-accent hover:underline">Clear filters</button></div></div>}
      </section>

      <section className="ng-scroll min-h-0 overflow-auto rounded-xl border border-fg/10 bg-recess/15 p-4" aria-label="Device details">
        {selected && <>
          <DevicePreview3D family={selected.chassis_asset} label={selected.name} />
          <div className="mt-4 flex items-start gap-3"><div className="min-w-0 flex-1"><p className="text-xs font-medium text-fg/45">{selected.vendor ?? 'NetGeo'}</p><h3 className="truncate font-display text-lg font-semibold text-fg">{selected.name}</h3></div>{!selected.builtin && <button onClick={() => setConfirmRemove(selected)} aria-label={`Delete ${selected.name}`} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-fg/45 hover:bg-danger/10 hover:text-danger"><Trash2 className="h-4 w-4" /></button>}</div>
          <div className="mt-3 flex flex-wrap gap-1.5"><Badge tone={evidenceTier(selected, selectedPack) === 'V' ? 'good' : 'warn'}>Evidence {evidenceTier(selected, selectedPack)}</Badge>{isEos(selected, selectedPack) && <Badge tone="danger">EoS</Badge>}{trademarkPending(selected, selectedPack) && <Badge tone="warn">Trademark pending</Badge>}<Badge>{devicePlacement(selected)}</Badge></div>
          <div className="mt-4 flex gap-1 border-b border-fg/10" role="tablist"><button role="tab" aria-selected={detailTab === 'details'} onClick={() => setDetailTab('details')} className={cn('px-3 py-2 text-xs font-semibold', detailTab === 'details' ? 'border-b-2 border-accent text-fg' : 'text-fg/45')}>Details</button><button role="tab" aria-selected={detailTab === 'modules'} onClick={() => setDetailTab('modules')} className={cn('px-3 py-2 text-xs font-semibold', detailTab === 'modules' ? 'border-b-2 border-accent text-fg' : 'text-fg/45')}>Modules {selected.slots?.length ? `(${selected.slots.length} slots)` : ''}</button></div>
          {detailTab === 'details' ? <div className="space-y-4 pt-4"><p className="text-sm leading-relaxed text-fg/65">{selected.description || 'No device description is available.'}</p><dl className="grid grid-cols-2 gap-2 text-xs">{[['Category', selected.category], ['Form factor', selected.physical?.form_factor], ['Rack units', selected.physical?.ru], ['Ports', selected.ports?.reduce((sum, port) => sum + port.count, 0)], ['Typical power', selected.power_watts_idle != null ? `${selected.power_watts_idle} W` : null], ['Maximum power', selected.power_watts_max != null ? `${selected.power_watts_max} W` : null]].map(([term, value]) => <div key={String(term)} className="rounded-lg bg-fg/5 p-2.5"><dt className="text-fg/40">{term}</dt><dd className="mt-1 font-medium text-fg/80">{value ?? 'Not specified'}</dd></div>)}</dl></div> : <ModulesPane device={selected} modules={modules.data ?? []} loading={modules.isLoading} />}
        </>}
      </section>
      {confirmRemove && <ConfirmDialog title={`Delete "${confirmRemove.name}"?`} message="This custom device type will be removed from the library. This can't be undone." confirmLabel="Delete" danger onConfirm={() => { remove.mutate(confirmRemove.id); setConfirmRemove(null); }} onCancel={() => setConfirmRemove(null)} />}
    </div>
  );
}

function ModulesPane({ device, modules, loading }: { device: DeviceType; modules: ModuleType[]; loading: boolean }) {
  if (loading) return <p role="status" className="pt-4 text-xs text-fg/45">Loading compatible modulesâ€¦</p>;
  if (!device.slots?.length) return <div className="pt-6 text-center text-fg/45"><Boxes className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">Fixed-configuration device</p><p className="mt-1 text-xs">This SKU has no modelled module slots.</p></div>;
  return <div className="space-y-3 pt-4">{device.slots.map((slot) => { const compatible = compatibleModules(device, slot, modules); return <section key={slot.id} className="rounded-lg border border-fg/10 bg-fg/3 p-3"><div className="flex items-start justify-between gap-2"><div><h4 className="text-xs font-semibold text-fg/85">{slot.id}</h4><p className="text-[10px] uppercase tracking-wider text-fg/40">{slot.slot_type} Â· {slot.position ?? 'position unspecified'}</p></div>{slot.default_module && <Badge tone="good">Default {slot.default_module}</Badge>}</div><div className="mt-2 flex flex-wrap gap-1.5">{compatible.length ? compatible.map((module) => <Badge key={module.part}>{module.part}</Badge>) : <span className="text-xs text-fg/40">No compatible modules in enabled packs.</span>}</div></section>; })}</div>;
}
