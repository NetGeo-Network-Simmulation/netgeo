import { AlertTriangle, ArrowDown, ArrowLeft, ArrowUp, House, Plus, Wifi, RotateCw, Trash2, X } from 'lucide-react';
import type { ReactNode } from 'react';
import type { FloorTile, RoomProduct, SiteCooling } from '@/api/client';
import { Select } from '@/components/ui/Select';
import { minutes, screenText, type RoomItemState } from '@/lib/three/roomLive';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';
import { ROOM_KINDS, ROOM_MODELS, ROW_STEP_M, defaultRoom, itemModel, modelId, freeMount, freeSpot, itemProblem, mountProblem, onSurface, rowName, rowProblem, rowsOf, withRow, type RoomItem, type RoomKind, type RoomMount, type RowSize, type SiteRoom } from '@/lib/three/roomPlan';
import { cn } from '@/lib/cn';

const STATUS: Record<SiteCooling['status'], { text: string; tone: string }> = {
  none: { text: 'No cooler placed', tone: 'text-[var(--ng-warning)]' },
  off: { text: 'No cooler is running', tone: 'text-danger' },
  unknown: { text: 'Enter the capacity of every cooler', tone: 'text-[var(--ng-warning)]' },
  insufficient: { text: 'Not enough cooling', tone: 'text-danger' },
  N: { text: 'Enough, but nothing in reserve if a cooler fails', tone: 'text-[var(--ng-warning)]' },
  'N+1': { text: 'Enough, even with the largest cooler out', tone: 'text-fg' },
};
const kw = (w: number) => `${(w / 1000).toFixed(w < 10000 ? 2 : 1)} kW`;
const field = 'w-full rounded-md border border-fg/15 bg-panel px-2 py-1.5 text-xs text-fg outline-none focus-visible:border-fg/50 focus-visible:ring-2 focus-visible:ring-fg/40';

function Num({ label, value, step, min, max, onCommit, placeholder }: {
  label: string; value: number | null; step: number; min?: number; max?: number; placeholder?: string; onCommit: (v: number | null) => void;
}) {
  return (
    <label className="grid min-w-0 gap-0.5 text-[11px] text-fg-muted">
      {label}
      <input key={value ?? ''} type="number" step={step} min={min} max={max} defaultValue={value ?? ''} placeholder={placeholder} className={field}
        onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }}
        onBlur={(e) => {
          const v = e.currentTarget.value === '' ? null : Number(e.currentTarget.value);
          if (v !== value && (v === null || (Number.isFinite(v) && e.currentTarget.validity.valid))) onCommit(v);
        }} />
    </label>
  );
}

const POWER: Record<SiteCooling['power']['status'], { text: string; tone: string }> = {
  none: { text: 'No UPS placed', tone: 'text-[var(--ng-warning)]' },
  off: { text: 'UPS switched off', tone: 'text-[var(--ng-warning)]' },
  unknown: { text: 'Enter the rating of the UPS', tone: 'text-[var(--ng-warning)]' },
  overload: { text: 'UPS too small for the racks', tone: 'text-danger' },
  N: { text: 'UPS carries the racks', tone: 'text-fg' },
  'N+1': { text: 'UPS carries the racks, even with one unit out', tone: 'text-fg' },
};
const DOT = { ok: 'bg-success', warn: 'bg-warning', bad: 'bg-danger', off: 'bg-fg/30' } as const;

function Switch({ label, on, hint, busy, onChange }: { label: string; on: boolean; hint?: string; busy: boolean; onChange: (on: boolean) => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} disabled={busy} title={hint} onClick={() => onChange(!on)}
      className="flex w-full items-center justify-between gap-2 rounded-lg border border-fg/10 px-2.5 py-2 text-xs text-fg hover:bg-fg/5 disabled:opacity-50">
      {label}
      <span className="flex items-center gap-1.5 text-fg-muted">{on ? 'On' : 'Off'}
        <span aria-hidden className={cn('relative h-4 w-7 rounded-full transition-colors', on ? 'bg-fg/70' : 'bg-fg/20')}>
          <span className={cn('absolute top-0.5 size-3 rounded-full bg-panel transition-all', on ? 'left-3.5' : 'left-0.5')} />
        </span>
      </span>
    </button>
  );
}

const n = (v: unknown) => Number(v).toLocaleString('en', { maximumFractionDigits: 2 });
const FIGURES: [string, string, (v: unknown) => string][] = [
  ['net_sensible_w', 'Net sensible cooling', (v) => `${n(Number(v) / 1000)} kW`], ['airflow_m3h', 'Airflow', (v) => `${n(v)} m³/h`], ['refrigerant', 'Refrigerant', String], ['input_w', 'Electrical input', (v) => `${n(v)} W`],
  ['rated_w', 'Output', (v) => `${n(Number(v) / 1000)} kW`], ['efficiency', 'Peak efficiency', (v) => `${n(Number(v) * 100)} %`],
  ['rated_a', 'Rated current', (v) => `${n(v)} A`], ['transfer_ms', 'Transfer time, below', (v) => `${n(v)} ms`],
  ['energy_wh', 'Rated energy', (v) => `${n(Number(v) / 1000)} kWh`], ['nominal_v', 'Nominal voltage', (v) => `${n(v)} V`], ['capacity_ah', 'Capacity', (v) => `${n(v)} Ah`], ['max_power_w', 'Maximum power', (v) => `${n(Number(v) / 1000)} kW`],
  ['prime_w', 'Prime rating', (v) => `${n(Number(v) / 1000)} kW`], ['tank_l', 'Fuel tank', (v) => `${n(v)} l`], ['radiated_w', 'Heat radiated around it', (v) => `${n(Number(v) / 1000)} kW`],
  ['float_loss_w', 'Loss on float', (v) => `${n(v)} W`], ['ventilation_m3h', 'Ventilation (IEC 62485-2)', (v) => `${n(v)} m³/h`], ['weight_kg', 'Weight', (v) => `${n(v)} kg`],
];
/** Published figures of a product, and for NetGeo's own designs the computed ones, marked as such. */
function Datasheet({ sheet }: { sheet: RoomProduct }) {
  const rows = [['Size, W x D x H', `${sheet.width_mm} x ${sheet.depth_mm} x ${sheet.height_mm} mm`, false], ...FIGURES.flatMap(([key, label, show]) => (key in sheet ? [[label, sheet[key] == null ? 'not stated' : show(sheet[key]), sheet.computed.includes(key)]] : [])),
    ...(sheet.derived.floor_load_kg_m2 ? [['Floor load', `${n(sheet.derived.floor_load_kg_m2)} kg/m²`, true]] : []), ...(sheet.derived.loss_full_load_w ? [['Heat at full load', `${n(sheet.derived.loss_full_load_w / 1000)} kW`, true]] : []),
    ...Object.entries(sheet.derived.fuel_min ?? {}).map(([load, m]) => [`Tank lasts at ${load} kW`, minutes(m), true] as const),
    ...Object.entries(sheet.derived.runtime_min ?? {}).map(([kw2, m]) => [`Runtime at ${kw2} kW`, `${n(m)} min`, true])] as [string, string, boolean][];
  return (
    <details className="rounded-lg border border-fg/10 bg-surface/70 p-2.5 text-xs">
      <summary className="cursor-pointer font-medium text-fg">Datasheet</summary>
      <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
        {rows.map(([label, value, own]) => <div key={label} className="contents"><dt className="text-fg-muted">{label}{own && <span title="Computed by NetGeo, not printed by a vendor"> *</span>}</dt><dd className="text-right text-fg">{value}</dd></div>)}
      </dl>
      <p className="mt-2 text-[11px] text-fg-muted">{sheet.notes}</p>
      <p className="mt-1 text-[11px] text-fg-muted">* computed by NetGeo</p>
      {sheet.sources.filter((q) => q.url).map((q) => <a key={q.url} href={q.url} target="_blank" rel="noreferrer" className="mt-1 block truncate text-[11px] text-fg underline underline-offset-2" title={q.title}>{q.title}</a>)}
    </details>
  );
}

/** The control panel of one cabinet, open while the camera stands in front of it. */
function ItemControls({ item, state, problem, busy, products, onPatch, onBack, onRemove }: {
  item: RoomItem; state: RoomItemState | undefined; problem: string | null; busy: boolean; products: readonly RoomProduct[];
  onPatch: (patch: Partial<RoomItem>) => void; onBack: () => void; onRemove: () => void;
}) {
  const kind = ROOM_KINDS[item.kind], text = screenText(item.kind, state), sheet = products.find((p) => p.id === modelId(item));
  return (
    <>
      <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-xs text-fg-muted hover:text-fg"><ArrowLeft className="size-3.5" /> Whole room</button>
      <div role="status" className="rounded-lg border border-fg/10 bg-surface/70 p-2.5">
        <div className="flex items-center gap-2 text-xs text-fg-muted"><span aria-hidden className={cn('size-2 rounded-full', DOT[text.tone])} /> {itemModel(item).label}</div>
        <div className="mt-1 text-xl font-medium text-fg">{text.big}</div>
        <div className="text-xs text-fg-muted">{text.small}{state?.load_w != null && `, ${kw(state.load_w)}`}</div>
      </div>
      <Switch label={kind.cools ? 'Cooling' : item.kind === 'ups' ? 'UPS output' : item.kind === 'genset' ? 'Automatic start' : item.kind === 'ats' ? 'Automatic transfer' : 'Battery breaker'} on={item.on !== false} busy={busy} onChange={(on) => onPatch({ on })} />
      {kind.cools && (
        <div className="grid grid-cols-2 gap-2">
          <Num label="Setpoint, °C" value={item.setpoint_c ?? 22} step={0.5} min={10} max={35} onCommit={(v) => v && onPatch({ setpoint_c: v })} />
          <Num label="Net capacity, kW" value={item.capacity_w ? item.capacity_w / 1000 : null} step={0.1} min={0.1} placeholder={sheet?.net_sensible_w ? String(Number(sheet.net_sensible_w) / 1000) : 'enter'} onCommit={(v) => onPatch({ capacity_w: v ? v * 1000 : null })} />
        </div>
      )}
      <label className="grid gap-0.5 text-[11px] text-fg-muted">Replace with
        <Select aria-label="Replace with" value={modelId(item)} onChange={(id) => onPatch({ kind: ROOM_MODELS[id]!.kind, model: id, capacity_w: null })}
          options={Object.entries(ROOM_MODELS).map(([value, m]) => ({ value, label: m.label }))} />
      </label>
      <div className="flex items-end gap-1.5">
        <Num label="Left/right, m" value={item.x} step={0.1} onCommit={(v) => v != null && onPatch({ x: v })} />
        <Num label="Back/front, m" value={item.z} step={0.1} onCommit={(v) => v != null && onPatch({ z: v })} />
        <button type="button" disabled={busy} aria-label={`Turn ${kind.label}`} title="Turn a quarter" onClick={() => onPatch({ turn: ((item.turn + 90) % 360) as RoomItem['turn'] })} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-fg"><RotateCw className="size-3.5" /></button>
        <button type="button" disabled={busy} aria-label={`Remove ${kind.label}`} title="Remove" onClick={onRemove} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-danger"><Trash2 className="size-3.5" /></button>
      </div>
      {problem && <p className="flex items-center gap-1 text-[11px] text-danger"><AlertTriangle className="size-3" /> It {problem}</p>}
      {sheet && <Datasheet sheet={sheet} />}
    </>
  );
}

/** A device of the topology that can hang in this room. */
export interface Mountable { id: string; name: string; model: string; /** Made for a ceiling. */ ceiling: boolean }
const WALLS: Record<RoomMount['turn'], string> = { 0: 'back wall', 90: 'left wall', 180: 'front wall', 270: 'right wall' };

function MountControls({ room, mount, device, busy, onPatch, onBack, onRemove }: {
  room: SiteRoom; mount: RoomMount; device: Mountable | undefined; busy: boolean; onPatch: (to: RoomMount) => void; onBack: () => void; onRemove: () => void;
}) {
  const problem = mountProblem(room, mount), put = (patch: Partial<RoomMount>) => onPatch(onSurface(room, { ...mount, ...patch }));
  const along = mount.turn % 180 ? 'z' : 'x';
  return (
    <>
      <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-xs text-fg-muted hover:text-fg"><ArrowLeft className="size-3.5" /> Whole room</button>
      <div className="rounded-lg border border-fg/10 bg-surface/70 p-2.5">
        <div className="text-sm font-medium text-fg">{device?.name ?? 'Device'}</div>
        <div className="text-xs text-fg-muted">{device?.model}</div>
        <div className="mt-1 text-xs text-fg-muted">{mount.on === 'ceiling' ? `On the ceiling, ${room.height_m} m up` : `On the ${WALLS[mount.turn]}, ${mount.up} m up`}</div>
      </div>
      <Select aria-label="Where it hangs" value={mount.on === 'ceiling' ? 'ceiling' : String(mount.turn)} disabled={busy}
        onChange={(v) => put(v === 'ceiling' ? { on: 'ceiling', x: mount.on === 'wall' ? 0 : mount.x, z: mount.on === 'wall' ? 0 : mount.z } : { on: 'wall', turn: Number(v) as RoomMount['turn'], up: mount.on === 'wall' ? mount.up : 1.5 })}
        options={[{ value: 'ceiling', label: 'Ceiling' }, ...([0, 90, 180, 270] as const).map((t) => ({ value: String(t), label: WALLS[t][0]!.toUpperCase() + WALLS[t].slice(1) }))]} />
      <div className="grid grid-cols-2 gap-2">
        {mount.on === 'ceiling' ? <>
          <Num label="Left/right, m" value={mount.x} step={0.1} onCommit={(v) => v != null && put({ x: v })} />
          <Num label="Back/front, m" value={mount.z} step={0.1} onCommit={(v) => v != null && put({ z: v })} />
        </> : <>
          <Num label="Along the wall, m" value={mount[along]} step={0.1} onCommit={(v) => v != null && put({ [along]: v })} />
          <Num label="Height, m" value={mount.up} step={0.1} min={0.3} max={room.height_m - 0.3} onCommit={(v) => v != null && put({ up: v })} />
        </>}
      </div>
      <p className="text-[11px] text-fg-muted">Drag it in the picture to move it. Its cable comes from the rack over the ceiling.</p>
      {problem && <p className="flex items-center gap-1 text-[11px] text-danger"><AlertTriangle className="size-3" /> It {problem}</p>}
      <button type="button" disabled={busy} onClick={onRemove} className="flex items-center gap-1.5 rounded-md border border-fg/15 px-2 py-1.5 text-xs text-fg-muted hover:bg-fg/8 hover:text-danger"><Trash2 className="size-3.5" /> Take it down</button>
    </>
  );
}

/** What hangs on the ceiling and the walls, and the devices that still wait for a place. */
function Mounts({ room, devices, busy, onChange, onFocus }: { room: SiteRoom; devices: readonly Mountable[]; busy: boolean; onChange: (room: SiteRoom) => void; onFocus: (id: string) => void }) {
  const mounts = (room.mounts ?? []).filter((m) => devices.some((d) => d.id === m.id)), waiting = devices.filter((d) => !mounts.some((m) => m.id === d.id));
  const hang = (d: Mountable, on: RoomMount['on']) => {
    const spot = freeMount({ ...room, mounts }, d.id, on);
    if (spot) { onChange({ ...room, mounts: [...mounts, spot] }); onFocus(d.id); }
  };
  const small = 'shrink-0 rounded-md border border-fg/15 px-1.5 py-1 text-[11px] text-fg hover:bg-fg/8 disabled:opacity-40';
  return (
    <section aria-label="On the ceiling and walls" className="grid gap-1 rounded-lg border border-fg/10 p-2 text-xs">
      <h3 className="flex items-center gap-1.5 font-medium text-fg"><Wifi className="size-3.5" aria-hidden /> On the ceiling and walls</h3>
      {!devices.length && <p className="text-[11px] text-fg-muted">Add an access point or an ONT to the topology, then hang it here.</p>}
      {mounts.map((m) => {
        const d = devices.find((q) => q.id === m.id)!;
        return (
          <button key={m.id} type="button" onClick={() => onFocus(m.id)} className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-left text-fg hover:bg-fg/10">
            <span className="min-w-0 flex-1 truncate">{d.name}</span>
            {mountProblem(room, m) ? <AlertTriangle className="size-3.5 shrink-0 text-danger" aria-label={`It ${mountProblem(room, m)}`} /> : <span className="shrink-0 text-fg-muted">{m.on === 'ceiling' ? 'ceiling' : WALLS[m.turn]}</span>}
          </button>
        );
      })}
      {waiting.map((d) => (
        <div key={d.id} className="flex min-w-0 items-center gap-1 px-1.5 py-0.5">
          <span className="min-w-0 flex-1 truncate text-fg-muted" title={d.model}>{d.name}</span>
          {d.ceiling && <button type="button" disabled={busy} onClick={() => hang(d, 'ceiling')} className={small} aria-label={`Hang ${d.name} on the ceiling`}>Ceiling</button>}
          <button type="button" disabled={busy} onClick={() => hang(d, 'wall')} className={small} aria-label={`Hang ${d.name} on a wall`}>Wall</button>
        </div>
      ))}
    </section>
  );
}

/** Size of the room round the racks and the free-standing equipment in it, with the heat balance of the site. */
export interface RowRack { id: string; name: string; row: string | null }
/** Rows of racks: where each stands, which way it faces and which racks are in it. */
function Rows({ room, sizes, racks, busy, onChange, onRackRow }: {
  room: SiteRoom; sizes: readonly RowSize[]; racks: readonly RowRack[]; busy: boolean; onChange: (room: SiteRoom) => void; onRackRow: (rackId: string, row: string) => void;
}) {
  const rows = rowsOf(room), at = (r: RowRack) => Math.max(0, rows.findIndex((q) => q.id === r.row));
  const set = (i: number, patch: Partial<(typeof rows)[number]>) => onChange({ ...room, rows: rows.map((r, k) => (k === i ? { ...r, ...patch } : r)) });
  const icon = 'grid h-6 w-6 place-items-center rounded text-fg-muted hover:bg-fg/10 hover:text-fg disabled:opacity-40';
  return (
    <section aria-label="Rows of racks" className="grid gap-1.5">
      {rows.map((row, i) => {
        const inside = racks.filter((r) => at(r) === i), problem = sizes.length === rows.length ? rowProblem(room, sizes, i) : null, name = rowName(i);
        return (
          <div key={row.id} role="group" aria-label={name} className="rounded-lg border border-fg/10 p-2 text-xs">
            <div className="flex items-center gap-0.5">
              <span className="min-w-0 flex-1 font-medium text-fg">{name} <span className="font-normal text-fg-muted">{inside.length ? `${inside.length} rack${inside.length === 1 ? '' : 's'}` : 'empty'}</span></span>
              <button type="button" disabled={busy} onClick={() => set(i, { z: +(row.z - ROW_STEP_M).toFixed(2) })} title="One floor tile towards the back wall" aria-label={`Move ${name} back`} className={icon}><ArrowUp className="size-3.5" aria-hidden /></button>
              <button type="button" disabled={busy} onClick={() => set(i, { z: +(row.z + ROW_STEP_M).toFixed(2) })} title="One floor tile towards the front wall" aria-label={`Move ${name} forward`} className={icon}><ArrowDown className="size-3.5" aria-hidden /></button>
              <button type="button" disabled={busy} onClick={() => set(i, { turn: row.turn ? 0 : 180 })} title="Face the other way" aria-label={`Turn ${name} round`} className={icon}><RotateCw className="size-3.5" aria-hidden /></button>
              {rows.length > 1 && <button type="button" disabled={busy || inside.length > 0} onClick={() => onChange({ ...room, rows: rows.filter((_, k) => k !== i) })} title={inside.length ? 'Move its racks to another row first' : 'Remove this row'} aria-label={`Remove ${name}`} className={icon}><Trash2 className="size-3.5" aria-hidden /></button>}
            </div>
            {problem && <div className="mt-0.5 text-[var(--ng-warning)]">It {problem}</div>}
            {rows.length > 1 && inside.map((r) => (
              <div key={r.id} className="mt-1 flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate text-fg-muted" title={r.name}>{r.name}</span>
                <Select value={row.id} disabled={busy} aria-label={`Row of ${r.name}`} className="w-24" onChange={(id) => onRackRow(r.id, id)} options={rows.map((q, k) => ({ value: q.id, label: rowName(k) }))} />
              </div>
            ))}
          </div>
        );
      })}
      {rows.length < 20 && (
        <button type="button" disabled={busy} onClick={() => onChange(withRow(room, sizes, crypto.randomUUID()))} title="Rows face each other over a cold aisle, or stand back to back over a hot one"
          className="flex items-center gap-1.5 rounded-md border border-fg/15 px-2 py-1.5 text-left text-xs text-fg hover:bg-fg/8 disabled:opacity-40"><Plus className="size-3.5 shrink-0" /> Row of racks</button>
      )}
    </section>
  );
}

export function RoomPanel({ siteName, room, row, racks, cooling, busy, focus, products, tiles, mountable, onFocus, onChange, onRackRow, onClose }: {
  siteName: string;
  room: SiteRoom | null;
  /** The rows as they stand. */
  row: readonly RowSize[];
  racks: readonly RowRack[];
  onRackRow: (rackId: string, row: string) => void;
  cooling: SiteCooling | undefined;
  busy: boolean;
  /** Id of the cabinet whose controls are open. */
  focus: string | null;
  products: readonly RoomProduct[];
  tiles: readonly FloorTile[];
  mountable: readonly Mountable[];
  onFocus: (id: string | null) => void;
  onChange: (room: SiteRoom | null) => void;
  onClose: () => void;
}) {
  const dock = useDock('plant-room', {
    mode: 'docked', rect: { x: window.innerWidth - 352, y: 72, w: 340, h: Math.max(240, Math.min(640, window.innerHeight - 160)) },
  });
  const setItem = (id: string, patch: Partial<RoomItem>) => room && onChange({ ...room, items: room.items.map((i) => (i.id === id ? { ...i, ...patch } : i)) });
  const picked = room?.items.find((i) => i.id === focus), hung = room?.mounts?.find((m) => m.id === focus);
  const add = (kind: RoomKind) => {
    const spot = room && freeSpot(room, kind, row);
    if (room && spot) onChange({ ...room, items: [...room.items, { id: crypto.randomUUID(), kind, ...spot }] });
  };
  const body: ReactNode = (
    <>
      <div data-dock-drag className="flex items-center justify-between border-b border-fg/10 px-3 py-2">
        <h2 className="flex min-w-0 items-center gap-2 text-xs font-medium text-fg/70"><House className="h-4 w-4 shrink-0 text-fg" aria-hidden /> <span className="truncate" title={siteName}>Room at {siteName}</span></h2>
        <div className="flex items-center gap-1">
          {dock.mode === 'floating' && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={dock.mode} onChange={dock.setMode} edge="right" />
          <button type="button" onClick={onClose} aria-label="Close room panel" className="grid h-6 w-6 place-items-center rounded text-fg/50 hover:bg-fg/10 hover:text-fg"><X className="h-3.5 w-3.5" aria-hidden /></button>
        </div>
      </div>
      <div className="ng-scroll min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {room && picked ? (
          <ItemControls key={picked.id} item={picked} state={cooling?.items.find((c) => c.id === picked.id)} problem={itemProblem(room, picked, row)} busy={busy} products={products}
            onPatch={(patch) => setItem(picked.id, patch)} onBack={() => onFocus(null)}
            onRemove={() => { onFocus(null); onChange({ ...room, items: room.items.filter((i) => i.id !== picked.id) }); }} />
        ) : room && hung ? (
          <MountControls key={hung.id} room={room} mount={hung} device={mountable.find((d) => d.id === hung.id)} busy={busy} onBack={() => onFocus(null)}
            onPatch={(to) => onChange({ ...room, mounts: room.mounts!.map((m) => (m.id === to.id ? to : m)) })}
            onRemove={() => { onFocus(null); onChange({ ...room, mounts: room.mounts!.filter((m) => m.id !== hung.id) }); }} />
        ) : !room ? (
          <button type="button" disabled={busy} onClick={() => onChange(defaultRoom(row[0]!))} className="w-full rounded-lg border border-fg/20 px-3 py-2 text-xs font-medium text-fg hover:bg-fg/8 disabled:opacity-40">Draw a room round these racks</button>
        ) : (
          <>
            <div className="grid grid-cols-3 gap-2">
              <Num label="Width, m" value={room.width_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, width_m: v })} />
              <Num label="Depth, m" value={room.depth_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, depth_m: v })} />
              <Num label="Height, m" value={room.height_m} step={0.1} min={2} max={12} onCommit={(v) => v && onChange({ ...room, height_m: v })} />
            </div>
            <label className="flex items-center gap-2 text-xs text-fg"><input type="checkbox" checked={room.walls} onChange={(e) => onChange({ ...room, walls: e.target.checked })} /> Show walls</label>
            {tiles.length > 0 && (
              <label className="grid gap-0.5 text-[11px] text-fg-muted" title={tiles[0]!.source.title}>Floor tiles in front of the racks
                <Select aria-label="Floor tiles in front of the racks" value={room.floor_tile ?? tiles[0]!.id} disabled={busy} onChange={(id) => onChange({ ...room, floor_tile: id })}
                  options={tiles.map((t) => ({ value: t.id, label: `${t.vendor} ${t.model}, ${Math.round(t.open_ratio * 100)} % open` }))} />
              </label>
            )}
            <Rows room={room} sizes={row} racks={racks} busy={busy} onChange={onChange} onRackRow={onRackRow} />
            <Switch label="Mains power" on={room.mains !== false} busy={busy} hint="Switch it off to play out a power cut" onChange={(mains) => onChange({ ...room, mains, outage_min: 0 })} />
            {room.mains === false && (
              <div className="grid gap-1">
                <Num label="Minutes into the power cut" value={room.outage_min ?? 0} step={5} min={0} onCommit={(v) => onChange({ ...room, outage_min: v ?? 0 })} />
                {cooling?.power.fuel_left_min != null && cooling.power.fuel_left_min > 0 && (
                  <button type="button" disabled={busy} onClick={() => onChange({ ...room, outage_min: Math.ceil((room.outage_min ?? 0) + cooling.power.fuel_left_min!) })} className="text-left text-xs text-fg-muted underline-offset-2 hover:text-fg hover:underline">Skip to when the fuel is gone</button>
                )}
                {!cooling?.power.fuel_left_min && cooling?.power.left_min != null && cooling.power.left_min > 0 && (
                  <button type="button" disabled={busy} onClick={() => onChange({ ...room, outage_min: Math.ceil((room.outage_min ?? 0) + cooling.power.left_min!) })} className="text-left text-xs text-fg-muted underline-offset-2 hover:text-fg hover:underline">Skip to when the batteries are empty</button>
                )}
              </div>
            )}
            {cooling && (
              <div role="status" className="rounded-lg border border-fg/10 bg-surface/70 p-2.5 text-xs">
                <div className={cn('font-medium', STATUS[cooling.status].tone)}>{STATUS[cooling.status].text}</div>
                <div className="mt-0.5 text-fg-muted" title={`Racks ${kw(cooling.it_load_w)}, UPS loss ${kw(cooling.ups_loss_w)}, lights ${kw(cooling.lights_w)}. Not included: ${cooling.not_included.join(', ')}`}>
                  Heat {cooling.lower_bound && 'at least '}{kw(cooling.load_w)}, cooling {kw(cooling.capacity_w)}{cooling.room_c != null && `, held at ${cooling.room_c} °C`}
                </div>
                <div className={cn('mt-1.5 font-medium', POWER[cooling.power.status].tone)}>{POWER[cooling.power.status].text}</div>
                <div className="mt-0.5 text-fg-muted">
                  {cooling.power.source === 'none' ? 'The room has no power left' : cooling.power.source === 'genset' ? 'Racks run on the generator' : cooling.power.source === 'battery' ? 'Racks run on battery' : 'Racks run on mains'}
                  {cooling.power.source === 'genset' && `, fuel for ${minutes(cooling.power.fuel_left_min)}`}
                  {cooling.power.left_min != null && cooling.power.left_min > 0 && `, about ${minutes(cooling.power.left_min)} on battery`}{cooling.down > 0 && `: ${cooling.down} devices are down`}
                  {cooling.power.source === 'none' && cooling.backed_up > 0 && `. ${cooling.backed_up} rack${cooling.backed_up === 1 ? ' runs' : 's run'} on backup of ${cooling.backed_up === 1 ? 'its' : 'their'} own`}
                </div>
                {cooling.hold_min && <div className="mt-0.5 text-fg-muted">{cooling.status === 'off' ? 'The' : 'Without cooling the'} air reaches {cooling.assumptions.limit_c} °C in about {[...new Set(cooling.hold_min)].join(' to ')} min{!!cooling.mass_unpublished && `, without the steel of ${cooling.mass_unpublished} devices of unpublished weight`}</div>}
                {cooling.air && <div className="mt-0.5 text-fg-muted" title={`${cooling.air.underfloor_pa} Pa under the floor, air leaves the racks ${cooling.air.rise_k} K warmer`}>Racks need {n(cooling.air.need_m3h)} m³/h of cold air, each tile passes {n(cooling.air.tile_m3h)}</div>}
                {cooling.warnings.map((w) => <div key={w} className="mt-0.5 text-[var(--ng-warning)]">{w[0]!.toUpperCase() + w.slice(1)}</div>)}
              </div>
            )}
            <Mounts room={room} devices={mountable} busy={busy} onChange={onChange} onFocus={onFocus} />
            <div className="grid grid-cols-2 gap-1.5">
              {(Object.keys(ROOM_KINDS) as RoomKind[]).map((kind) => {
                const full = !freeSpot(room, kind, row);
                return (
                  <button key={kind} type="button" disabled={busy || full} onClick={() => add(kind)} title={full ? 'No free place left in this room' : undefined}
                    className="flex items-center gap-1.5 rounded-md border border-fg/15 px-2 py-1.5 text-left text-xs text-fg hover:bg-fg/8 disabled:cursor-not-allowed disabled:opacity-40">
                    <Plus className="size-3.5 shrink-0" /> {ROOM_KINDS[kind].label}
                  </button>
                );
              })}
            </div>
            <div className="grid grid-cols-1 gap-1" role="list" aria-label="Equipment in the room">
              {room.items.map((item) => {
                const text = screenText(item.kind, cooling?.items.find((c) => c.id === item.id)), problem = itemProblem(room, item, row);
                return (
                  <button key={item.id} type="button" role="listitem" onClick={() => onFocus(item.id)} title="Go to its control panel"
                    className="flex min-w-0 items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs text-fg hover:bg-fg/10">
                    <span aria-hidden className={cn('size-2 shrink-0 rounded-full', DOT[text.tone])} />
                    <span className="min-w-0 flex-1 truncate">{itemModel(item).label}</span>
                    {problem ? <AlertTriangle className="size-3.5 shrink-0 text-danger" aria-label={`It ${problem}`} /> : <span className="shrink-0 text-fg-muted">{text.big}</span>}
                  </button>
                );
              })}
            </div>
            <button type="button" disabled={busy} onClick={() => onChange(null)} className="text-xs text-fg-muted underline-offset-2 hover:text-danger hover:underline">Remove the room</button>
          </>
        )}
      </div>
    </>
  );
  if (dock.mode === 'floating') {
    return <FloatingWindow label="Room" rect={dock.rect} onRect={dock.setRect} collapsed={dock.collapsed} onClose={onClose} panel="plant-room">{body}</FloatingWindow>;
  }
  return (
    <section id="plant-room-panel" aria-label="Room plan" data-occupant data-docked="right"
      className="glass-strong absolute right-3 top-3 z-20 flex max-h-[calc(100%-96px)] w-72 flex-col animate-fade-in overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg">
      {body}
    </section>
  );
}
