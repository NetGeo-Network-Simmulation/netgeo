import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { AlertTriangle, Boxes, Loader2, MapPin, Plus, Search, Trash2 } from 'lucide-react';
import { devicePacksApi, deviceTypesApi, type ApiError, type DevicePack, type DeviceSlot, type DeviceType } from '@/api/client';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { Select } from '@/components/ui/Select';
import { cn } from '@/lib/cn';
import { DevicePreview3D } from './DevicePreview3D';
import { isRackUnit } from '@/components/rack/deviceTypes';
import { chassisFamilyForType } from '@/lib/three/bootAssets';
import { FidelityLabel } from '@/components/ui/FidelityLabel';

const ROW_HEIGHT = 64;
const LIST_HEIGHT = 392;
const OVERSCAN = 4;
type Placement = 'all' | 'indoor' | 'outdoor';
type DetailTab = 'details' | 'modules';

function packFor(device: DeviceType, packs: DevicePack[]): DevicePack | undefined {
  return packs.find((pack) => pack.id === device.id.split(':', 1)[0]);
}

/* The backend types these three (UX-BE). An older backend omits them, so absence reads as a neutral
 * value (indoor / unverified-pack / unknown lifecycle) instead of a guess from free text. */
export const devicePlacement = (device: DeviceType): Exclude<Placement, 'all'> => device.placement ?? 'indoor';
export const evidenceTier = (device: DeviceType): NonNullable<DeviceType['evidence_tier']> =>
  device.evidence_tier ?? (device.id.includes(':') ? 'Mixed' : 'Core');
/** Where a unit of this type is installed, in words. */
export function whereItGoes(device: DeviceType): string {
  const form = device.physical?.form_factor ?? '';
  if (!device.physical || form === 'virtual') return 'Exists in the topology only, it has no physical form';
  if (/^0U/.test(form)) return 'Goes upright on a rear post of a rack, takes no units';
  if (/floor/.test(form)) return 'Stands on the floor of the room, beside the racks';
  if (isRackUnit(device)) return `Goes in a rack, takes ${device.physical?.ru ?? 1}U`;
  if (/ceiling|wall/.test(form) && devicePlacement(device) === 'indoor') return `Goes on a ${[/ceiling/.test(form) && 'ceiling', /wall/.test(form) && 'wall'].filter(Boolean).join(' or ')}`;
  if (devicePlacement(device) === 'outdoor' || /pole|strand|outdoor/.test(form)) return 'Goes outdoors, on a pole or a wall';
  return 'Stands on a desk, or on a shelf in a rack';
}
const lifecycle = (device: DeviceType) => device.lifecycle_status ?? 'unknown';

function trademarkPending(device: DeviceType, pack?: DevicePack): boolean {
  if (!pack?.assets) return false;
  if (device.chassis_asset && pack.assets[device.chassis_asset]?.trademark_pending) return true;
  const localId = device.id.split(':').slice(1).join(':');
  return Object.entries(pack.assets).some(([key, asset]) => asset.trademark_pending && (key === `chassis-${localId}` || key.endsWith(localId)));
}

function Badge({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: 'neutral' | 'good' | 'warn' | 'danger' }) {
  return <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-semibold', tone === 'good' && 'border-success/30 bg-success/10 text-success', tone === 'warn' && 'border-warning/30 bg-warning/10 text-warning', tone === 'danger' && 'border-danger/30 bg-danger/10 text-danger', tone === 'neutral' && 'border-fg/15 bg-fg/5 text-fg/55')}>{children}</span>;
}

export function DeviceLibraryBrowser({ types, isLoading, isError, error, onChanged, onAdd }: { types: DeviceType[] | undefined; isLoading: boolean; isError: boolean; error: ApiError | null; onChanged: () => void; onAdd?: (type: DeviceType) => void }) {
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

  if (isLoading) return <div className="grid h-full place-items-center text-fg/45"><div className="text-center"><Loader2 className="mx-auto h-6 w-6 animate-spin" /><p className="mt-2 text-xs">Loading device library…</p></div></div>;
  if (isError) return <div className="grid h-full place-items-center text-center text-danger"><div><AlertTriangle className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">Couldn’t load device types.</p><p className="mt-1 text-xs text-fg/45">{error?.message ?? 'Check your connection and try again.'}</p></div></div>;
  if (!all.length) return <div className="grid h-full place-items-center text-fg/45"><div className="text-center"><Boxes className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">No device types yet.</p></div></div>;

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(430px,0.95fr)_minmax(0,1.05fr)] gap-4 max-[1279px]:grid-cols-[minmax(380px,0.9fr)_minmax(0,1.1fr)]">
      <section className="flex min-h-0 flex-col rounded-xl border border-fg/10 bg-recess/15" aria-label="Device catalogue">
        <div className="space-y-2 border-b border-fg/10 p-3">
          <label className="relative block">
            <span className="sr-only">Search devices</span><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-fg/35" />
            <input value={query} onChange={(event) => { setQuery(event.target.value); setScrollTop(0); }} placeholder="Search SKU, vendor, or model…" className="h-9 w-full rounded-lg border border-fg/10 bg-recess/35 pl-9 pr-3 text-sm text-fg outline-none placeholder:text-fg/35 focus:border-fg/50" />
          </label>
          <div className="grid grid-cols-3 gap-2">
            <Select aria-label="Vendor" value={vendor} onChange={setVendor} options={[{ value: 'all', label: 'All vendors' }, ...vendors.map((value) => ({ value, label: value }))]} className="w-full" />
            <Select aria-label="Category" value={category} onChange={setCategory} options={[{ value: 'all', label: 'All categories' }, ...categories.map((value) => ({ value, label: value }))]} className="w-full" />
            <Select aria-label="Placement" value={placement} onChange={(value) => setPlacement(value as Placement)} options={[{ value: 'all', label: 'Any placement' }, { value: 'indoor', label: 'Indoor' }, { value: 'outdoor', label: 'Outdoor' }]} className="w-full" />
          </div>
          <p className="text-[10px] font-medium text-fg/40">{filtered.length} of {all.length} SKUs</p>
        </div>
        {filtered.length ? (
          <div ref={listRef} role="listbox" aria-label="Device SKUs" tabIndex={0} aria-activedescendant={selected ? `device-${selected.id}` : undefined} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)} onKeyDown={(event) => {
            const index = selected ? filtered.indexOf(selected) : 0;
            if (event.key === 'ArrowDown') { event.preventDefault(); selectIndex(index + 1); }
            if (event.key === 'ArrowUp') { event.preventDefault(); selectIndex(index - 1); }
            if (event.key === 'Home') { event.preventDefault(); selectIndex(0); }
            if (event.key === 'End') { event.preventDefault(); selectIndex(filtered.length - 1); }
          }} className="ng-scroll min-h-0 flex-1 overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-fg/40" style={{ height: LIST_HEIGHT }}>
            <div className="relative" style={{ height: filtered.length * ROW_HEIGHT }}>
              {visible.map((item, offset) => <button key={item.id} id={`device-${item.id}`} role="option" aria-selected={item.id === selected?.id} onClick={() => setSelectedId(item.id)} className={cn('absolute left-0 flex w-full items-center gap-3 border-b border-fg/8 px-3 text-left transition-colors hover:bg-fg/5', item.id === selected?.id && 'bg-fg/10')} style={{ height: ROW_HEIGHT, top: (start + offset) * ROW_HEIGHT }}>
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-fg/8 text-xs font-bold uppercase text-fg/60">{(item.vendor ?? item.name).slice(0, 2)}</span>
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-fg/90">{item.name}</span><span className="block truncate text-[11px] text-fg/40">{item.vendor ?? 'NetGeo'}, {item.category}, {devicePlacement(item)}</span></span>
                <FidelityLabel fidelity={item.fidelity} />
              </button>)}
            </div>
          </div>
        ) : <div className="grid flex-1 place-items-center px-6 text-center text-fg/45"><div><Search className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">No matching devices</p><button onClick={() => { setQuery(''); setVendor('all'); setCategory('all'); setPlacement('all'); }} className="mt-2 text-xs font-medium text-fg hover:underline">Clear filters</button></div></div>}
      </section>

      <section className="ng-scroll min-h-0 overflow-auto rounded-xl border border-fg/10 bg-recess/15 p-4" aria-label="Device details">
        {selected && <>
          <DevicePreview3D family={chassisFamilyForType(selected)} label={selected.name} fidelity={selected.fidelity} />
          <div className="mt-4 flex items-start gap-3"><div className="min-w-0 flex-1"><p className="text-xs font-medium text-fg/45">{selected.vendor ?? 'NetGeo'}</p><h3 className="truncate font-display text-lg font-semibold text-fg">{selected.name}</h3><p className="mt-1 flex items-center gap-1.5 text-xs text-fg/60"><MapPin className="h-3.5 w-3.5 shrink-0" aria-hidden />{whereItGoes(selected)}</p></div>{onAdd && <button onClick={() => onAdd(selected)} className="flex h-9 shrink-0 items-center gap-1.5 rounded-full bg-accent px-4 text-xs font-medium text-accent-fg hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"><Plus className="h-4 w-4" aria-hidden />Add to topology</button>}{!selected.builtin && <button onClick={() => setConfirmRemove(selected)} aria-label={`Delete ${selected.name}`} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-fg/45 hover:bg-danger/10 hover:text-danger"><Trash2 className="h-4 w-4" /></button>}</div>
              <div className="mt-3 flex flex-wrap gap-1.5"><Badge tone={evidenceTier(selected) === 'V' ? 'good' : 'warn'}>Evidence {evidenceTier(selected)}</Badge>{lifecycle(selected) === 'eos' && <Badge tone="danger">EoS</Badge>}{lifecycle(selected) === 'current' && <Badge tone="good">Current</Badge>}{trademarkPending(selected, selectedPack) && <Badge tone="warn">Trademark pending</Badge>}<Badge>{devicePlacement(selected)}</Badge>{selected.generic && <Badge>Generic, not a product</Badge>}{selected.fidelity === 'verified' && <Badge>Verified</Badge>}{selected.fidelity === 'spec-verified' && <Badge>Spec-verified layout</Badge>}</div>
          <div className="mt-4 flex gap-1 border-b border-fg/10" role="tablist"><button role="tab" aria-selected={detailTab === 'details'} onClick={() => setDetailTab('details')} className={cn('px-3 py-2 text-xs font-semibold', detailTab === 'details' ? 'border-b-2 border-fg/40 text-fg' : 'text-fg/45')}>Details</button><button role="tab" aria-selected={detailTab === 'modules'} onClick={() => setDetailTab('modules')} className={cn('px-3 py-2 text-xs font-semibold', detailTab === 'modules' ? 'border-b-2 border-fg/40 text-fg' : 'text-fg/45')}>Modules {selected.slots?.length ? `(${selected.slots.length} slots)` : ''}</button></div>
          {detailTab === 'details' ? <div className="space-y-4 pt-4"><p className="text-sm leading-relaxed text-fg/65">{selected.description || 'No device description is available.'}</p><dl className="grid grid-cols-2 gap-2 text-xs">{[['Category', selected.category], ['Form factor', selected.physical?.form_factor], ['Rack units', isRackUnit(selected) ? selected.physical?.ru : 'Not rack equipment'], ['Ports', selected.ports?.reduce((sum, port) => sum + port.count, 0)], ['Size', sizeOf(selected)], ['Weight', weightOf(selected)], ['Typical power', wattsOf(selected, 'typical_w')], ['Maximum power', wattsOf(selected, 'max_w')]].map(([term, value]) => <div key={String(term)} className="rounded-lg bg-fg/5 p-2.5"><dt className="text-fg/40">{term}</dt><dd className="mt-1 font-medium text-fg/80">{value ?? 'Not specified'}</dd></div>)}</dl></div> : <ModulesPane device={selected} />}
        </>}
      </section>
      {confirmRemove && <ConfirmDialog title={`Delete "${confirmRemove.name}"?`} message="This custom device type will be removed from the library. This can't be undone." confirmLabel="Delete" danger onConfirm={() => { remove.mutate(confirmRemove.id); setConfirmRemove(null); }} onCancel={() => setConfirmRemove(null)} />}
    </div>
  );
}

const NOT_PUBLISHED = 'Not published';

function wattsOf(t: DeviceType, key: 'typical_w' | 'max_w'): string {
  const watts = key === 'max_w' ? t.power_watts_max : t.power_watts_idle;
  return watts == null || t.power_provenance?.[key] === 'UNVERIFIED' ? NOT_PUBLISHED : `${watts} W`;
}

function sizeOf(t: DeviceType): string {
  const { width_mm: w, depth_mm: d, height_mm: h } = t.physical ?? {};
  const known = [w && `${w} W`, d && `${d} D`, h && `${h} H`].filter(Boolean);
  return known.length ? `${known.join(' x ')} mm${t.size_estimated ? ', estimated' : ''}` : NOT_PUBLISHED;
}

function weightOf(t: DeviceType): string {
  const { weight_kg: kg, weight_max_kg: most } = t.physical ?? {};
  return kg != null ? `${kg} kg` : most != null ? `${most} kg at most` : NOT_PUBLISHED;
}

function ModulesPane({ device }: { device: DeviceType }) {
  if (!device.slots?.length) return <div className="pt-6 text-center text-fg/45"><Boxes className="mx-auto h-6 w-6" /><p className="mt-2 text-sm">Fixed-configuration device</p><p className="mt-1 text-xs">This SKU has no modelled module slots.</p></div>;
  return <div className="space-y-3 pt-4">{device.slots.map((slot) => <SlotModules key={slot.id} device={device} slot={slot} />)}</div>;
}

/** The backend decides what fits (`GET /device-types/{id}/compatible-modules`); nothing is re-derived here. */
function SlotModules({ device, slot }: { device: DeviceType; slot: DeviceSlot }) {
  const fits = useQuery({ queryKey: ['device-type-modules', device.id, slot.id], queryFn: () => deviceTypesApi.compatibleModules(device.id, { slot_id: slot.id }), staleTime: 60_000 });
  return <section className="rounded-lg border border-fg/10 bg-fg/3 p-3"><div className="flex items-start justify-between gap-2"><div><h4 className="text-xs font-semibold text-fg/85">{slot.id}</h4><p className="text-[10px] text-fg/40">{slot.slot_type}, {slot.position ?? 'position unspecified'}</p></div>{slot.default_module && <Badge tone="good">Default {slot.default_module}</Badge>}</div><div className="mt-2 flex flex-wrap gap-1.5">{fits.isLoading ? <span role="status" className="text-xs text-fg/45">Loading compatible modules…</span> : fits.isError ? <span role="alert" className="text-xs text-danger">Couldn’t load compatible modules: {(fits.error as unknown as ApiError).message}</span> : fits.data?.length ? fits.data.map((row) => <Badge key={row.module.part}>{row.module.part}</Badge>) : <span className="text-xs text-fg/40">No compatible modules in enabled packs.</span>}</div></section>;
}
