import { AlertTriangle, ArrowLeft, House, Plus, RotateCw, Trash2, X } from 'lucide-react';
import type { ReactNode } from 'react';
import type { DeviceType, SiteCooling } from '@/api/client';
import { Select } from '@/components/ui/Select';
import { screenText, type RoomItemState } from '@/lib/three/roomLive';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';
import { ROOM_KINDS, defaultRoom, freeSpot, itemProblem, type RoomItem, type RoomKind, type RowSize, type SiteRoom } from '@/lib/three/roomPlan';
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

/** The control panel of one cabinet, open while the camera stands in front of it. */
function ItemControls({ item, state, problem, busy, upsModels, onPatch, onBack, onRemove }: {
  item: RoomItem; state: RoomItemState | undefined; problem: string | null; busy: boolean; upsModels: readonly DeviceType[];
  onPatch: (patch: Partial<RoomItem>) => void; onBack: () => void; onRemove: () => void;
}) {
  const kind = ROOM_KINDS[item.kind], text = screenText(item.kind, state), model = upsModels.find((m) => m.id === item.device_type_id);
  return (
    <>
      <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-xs text-fg-muted hover:text-fg"><ArrowLeft className="size-3.5" /> Whole room</button>
      <div role="status" className="rounded-lg border border-fg/10 bg-surface/70 p-2.5">
        <div className="flex items-center gap-2 text-xs text-fg-muted"><span aria-hidden className={cn('size-2 rounded-full', DOT[text.tone])} /> {kind.label}</div>
        <div className="mt-1 text-xl font-medium text-fg">{text.big}</div>
        <div className="text-xs text-fg-muted">{text.small}{state?.load_w != null && `, ${kw(state.load_w)}`}</div>
      </div>
      <Switch label={kind.cools ? 'Cooling' : item.kind === 'ups' ? 'UPS output' : 'Battery breaker'} on={item.on !== false} busy={busy} onChange={(on) => onPatch({ on })} />
      {kind.cools && (
        <div className="grid grid-cols-2 gap-2">
          <Num label="Setpoint, °C" value={item.setpoint_c ?? 22} step={0.5} min={10} max={35} onCommit={(v) => v && onPatch({ setpoint_c: v })} />
          <Num label="Net capacity, kW" value={item.capacity_w ? item.capacity_w / 1000 : null} step={0.1} min={0.1} placeholder="datasheet" onCommit={(v) => onPatch({ capacity_w: v ? v * 1000 : null })} />
        </div>
      )}
      {item.kind === 'ups' && (
        <>
          <Select aria-label="UPS model" value={item.device_type_id ?? ''} onChange={(id) => onPatch({ device_type_id: id || null })} className="w-full"
            options={[{ value: '', label: 'Own rating' }, ...upsModels.map((m) => ({ value: m.id, label: `${m.name} (${kw(Number(m.power_source?.rated_w ?? 0))})` }))]} />
          {!model && <Num label="Output rating, kW (VA times power factor)" value={item.rated_w ? item.rated_w / 1000 : null} step={0.1} min={0.1} placeholder="datasheet" onCommit={(v) => onPatch({ rated_w: v ? v * 1000 : null })} />}
        </>
      )}
      {item.kind === 'battery' && (
        <div className="grid grid-cols-2 gap-2">
          <Num label="Rated energy, kWh" value={item.energy_wh ? item.energy_wh / 1000 : null} step={0.1} min={0.1} placeholder="datasheet" onCommit={(v) => onPatch({ energy_wh: v ? v * 1000 : null })} />
          <label className="grid gap-0.5 text-[11px] text-fg-muted">Type
            <Select aria-label="Battery type" value={item.chemistry ?? 'vrla'} onChange={(v) => onPatch({ chemistry: v as 'vrla' | 'lfp' })} options={[{ value: 'vrla', label: 'Lead-acid' }, { value: 'lfp', label: 'Lithium' }]} />
          </label>
        </div>
      )}
      <label className="grid gap-0.5 text-[11px] text-fg-muted">Replace with
        <Select aria-label="Replace with" value={item.kind} onChange={(v) => onPatch({ kind: v as RoomKind, device_type_id: null })} options={(Object.keys(ROOM_KINDS) as RoomKind[]).map((k) => ({ value: k, label: ROOM_KINDS[k].label }))} />
      </label>
      <div className="flex items-end gap-1.5">
        <Num label="Left/right, m" value={item.x} step={0.1} onCommit={(v) => v != null && onPatch({ x: v })} />
        <Num label="Back/front, m" value={item.z} step={0.1} onCommit={(v) => v != null && onPatch({ z: v })} />
        <button type="button" disabled={busy} aria-label={`Turn ${kind.label}`} title="Turn a quarter" onClick={() => onPatch({ turn: ((item.turn + 90) % 360) as RoomItem['turn'] })} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-fg"><RotateCw className="size-3.5" /></button>
        <button type="button" disabled={busy} aria-label={`Remove ${kind.label}`} title="Remove" onClick={onRemove} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-danger"><Trash2 className="size-3.5" /></button>
      </div>
      {problem && <p className="flex items-center gap-1 text-[11px] text-danger"><AlertTriangle className="size-3" /> It {problem}</p>}
    </>
  );
}

/** Size of the room round the racks and the free-standing equipment in it, with the heat balance of the site. */
export function RoomPanel({ siteName, room, row, cooling, busy, focus, upsModels, onFocus, onChange, onClose }: {
  siteName: string;
  room: SiteRoom | null;
  row: RowSize;
  cooling: SiteCooling | undefined;
  busy: boolean;
  /** Id of the cabinet whose controls are open. */
  focus: string | null;
  upsModels: readonly DeviceType[];
  onFocus: (id: string | null) => void;
  onChange: (room: SiteRoom | null) => void;
  onClose: () => void;
}) {
  const dock = useDock('plant-room', {
    mode: 'docked', rect: { x: window.innerWidth - 352, y: 72, w: 340, h: Math.max(240, Math.min(640, window.innerHeight - 160)) },
  });
  const setItem = (id: string, patch: Partial<RoomItem>) => room && onChange({ ...room, items: room.items.map((i) => (i.id === id ? { ...i, ...patch } : i)) });
  const picked = room?.items.find((i) => i.id === focus);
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
          <ItemControls key={picked.id} item={picked} state={cooling?.items.find((c) => c.id === picked.id)} problem={itemProblem(room, picked, row)} busy={busy} upsModels={upsModels}
            onPatch={(patch) => setItem(picked.id, patch)} onBack={() => onFocus(null)}
            onRemove={() => { onFocus(null); onChange({ ...room, items: room.items.filter((i) => i.id !== picked.id) }); }} />
        ) : !room ? (
          <button type="button" disabled={busy} onClick={() => onChange(defaultRoom(row))} className="w-full rounded-lg border border-fg/20 px-3 py-2 text-xs font-medium text-fg hover:bg-fg/8 disabled:opacity-40">Draw a room round these racks</button>
        ) : (
          <>
            <div className="grid grid-cols-3 gap-2">
              <Num label="Width, m" value={room.width_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, width_m: v })} />
              <Num label="Depth, m" value={room.depth_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, depth_m: v })} />
              <Num label="Height, m" value={room.height_m} step={0.1} min={2} max={12} onCommit={(v) => v && onChange({ ...room, height_m: v })} />
            </div>
            <label className="flex items-center gap-2 text-xs text-fg"><input type="checkbox" checked={room.walls} onChange={(e) => onChange({ ...room, walls: e.target.checked })} /> Show walls</label>
            <Switch label="Mains power" on={room.mains !== false} busy={busy} hint="Switch it off to play out a power cut" onChange={(mains) => onChange({ ...room, mains })} />
            {cooling && (
              <div role="status" className="rounded-lg border border-fg/10 bg-surface/70 p-2.5 text-xs">
                <div className={cn('font-medium', STATUS[cooling.status].tone)}>{STATUS[cooling.status].text}</div>
                <div className="mt-0.5 text-fg-muted" title={`Racks ${kw(cooling.it_load_w)}, UPS loss ${kw(cooling.ups_loss_w)}, lights ${kw(cooling.lights_w)}. Not included: ${cooling.not_included.join(', ')}`}>
                  Heat {kw(cooling.load_w)}, cooling {kw(cooling.capacity_w)}{cooling.room_c != null && `, held at ${cooling.room_c} °C`}
                </div>
                <div className={cn('mt-1.5 font-medium', POWER[cooling.power.status].tone)}>{POWER[cooling.power.status].text}</div>
                <div className="mt-0.5 text-fg-muted">
                  {cooling.power.source === 'none' ? 'The racks are without power' : cooling.power.source === 'battery' ? 'Racks run on battery' : 'Racks run on mains'}
                  {cooling.power.runtime_min != null && `, about ${Math.round(cooling.power.runtime_min)} min on battery`}
                </div>
                {cooling.hold_min && <div className="mt-0.5 text-fg-muted">{cooling.mains ? 'Without cooling the' : 'The'} air reaches {cooling.assumptions.limit_c} °C in about {cooling.hold_min[0]} to {cooling.hold_min[1]} min</div>}
                {cooling.warnings.map((w) => <div key={w} className="mt-0.5 text-[var(--ng-warning)]">{w[0]!.toUpperCase() + w.slice(1)}</div>)}
              </div>
            )}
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
            <div className="grid gap-1" role="list" aria-label="Equipment in the room">
              {room.items.map((item) => {
                const text = screenText(item.kind, cooling?.items.find((c) => c.id === item.id)), problem = itemProblem(room, item, row);
                return (
                  <button key={item.id} type="button" role="listitem" onClick={() => onFocus(item.id)} title="Go to its control panel"
                    className="flex items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs text-fg hover:bg-fg/10">
                    <span aria-hidden className={cn('size-2 shrink-0 rounded-full', DOT[text.tone])} />
                    <span className="min-w-0 flex-1 truncate">{ROOM_KINDS[item.kind].label}</span>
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
