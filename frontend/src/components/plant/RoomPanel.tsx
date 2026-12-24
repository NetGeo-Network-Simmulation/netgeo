import { AlertTriangle, Plus, RotateCw, Trash2, X } from 'lucide-react';
import type { ReactNode } from 'react';
import type { SiteCooling } from '@/api/client';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';
import { ROOM_KINDS, defaultRoom, freeSpot, itemProblem, type RoomItem, type RoomKind, type RowSize, type SiteRoom } from '@/lib/three/roomPlan';
import { cn } from '@/lib/cn';

const STATUS: Record<SiteCooling['status'], { text: string; tone: string }> = {
  none: { text: 'No cooler placed', tone: 'text-[var(--ng-warning)]' },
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

/** Size of the room round the racks and the free-standing equipment in it, with the heat balance of the site. */
export function RoomPanel({ siteName, room, row, cooling, busy, onChange, onClose }: {
  siteName: string;
  room: SiteRoom | null;
  row: RowSize;
  cooling: SiteCooling | undefined;
  busy: boolean;
  onChange: (room: SiteRoom | null) => void;
  onClose: () => void;
}) {
  const dock = useDock('plant-room', {
    mode: 'docked', rect: { x: window.innerWidth - 352, y: 72, w: 340, h: Math.max(240, Math.min(640, window.innerHeight - 160)) },
  });
  const setItem = (id: string, patch: Partial<RoomItem>) => room && onChange({ ...room, items: room.items.map((i) => (i.id === id ? { ...i, ...patch } : i)) });
  const add = (kind: RoomKind) => {
    const spot = room && freeSpot(room, kind, row);
    if (room && spot) onChange({ ...room, items: [...room.items, { id: crypto.randomUUID(), kind, ...spot }] });
  };
  const body: ReactNode = (
    <>
      <div data-dock-drag className="flex items-center justify-between border-b border-fg/10 px-3 py-2.5">
        <div className="min-w-0">
          <h2 className="text-sm font-medium text-fg">Room</h2>
          <p className="truncate text-[11px] text-fg/50" title={siteName}>{siteName}: floor plan and cooling</p>
        </div>
        <div className="flex items-center gap-1">
          {dock.mode === 'floating' && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={dock.mode} onChange={dock.setMode} edge="right" />
          <button type="button" onClick={onClose} aria-label="Close room panel" className="grid size-8 place-items-center rounded-lg text-fg/55 transition-colors hover:bg-fg/8 hover:text-fg"><X className="size-4" aria-hidden /></button>
        </div>
      </div>
      <div className="ng-scroll min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {!room ? (
          <button type="button" disabled={busy} onClick={() => onChange(defaultRoom(row))} className="w-full rounded-lg border border-fg/20 px-3 py-2 text-xs font-medium text-fg hover:bg-fg/8 disabled:opacity-40">Draw a room round these racks</button>
        ) : (
          <>
            <div className="grid grid-cols-3 gap-2">
              <Num label="Width, m" value={room.width_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, width_m: v })} />
              <Num label="Depth, m" value={room.depth_m} step={0.6} min={1.8} max={60} onCommit={(v) => v && onChange({ ...room, depth_m: v })} />
              <Num label="Height, m" value={room.height_m} step={0.1} min={2} max={12} onCommit={(v) => v && onChange({ ...room, height_m: v })} />
            </div>
            <label className="flex items-center gap-2 text-xs text-fg"><input type="checkbox" checked={room.walls} onChange={(e) => onChange({ ...room, walls: e.target.checked })} /> Show walls</label>
            {cooling && (
              <div role="status" className="rounded-lg border border-fg/10 bg-surface/70 p-2.5 text-xs">
                <div className={cn('font-medium', STATUS[cooling.status].tone)}>{STATUS[cooling.status].text}</div>
                <div className="mt-0.5 text-fg-muted">Heat {kw(cooling.load_w)}, cooling {kw(cooling.capacity_w)}</div>
                {cooling.hold_min && <div className="mt-0.5 text-fg-muted">Without cooling the air reaches {cooling.assumptions.limit_c} °C in about {cooling.hold_min[0]} to {cooling.hold_min[1]} min</div>}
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
            {room.items.map((item) => {
              const problem = itemProblem(room, item, row), kind = ROOM_KINDS[item.kind];
              return (
                <fieldset key={item.id} className="rounded-lg border border-fg/10 bg-surface/70 p-2.5">
                  <legend className="px-1 text-xs font-medium text-fg">{kind.label}</legend>
                  <div className="flex items-end gap-1.5">
                    <Num label="Left/right, m" value={item.x} step={0.1} onCommit={(v) => v != null && setItem(item.id, { x: v })} />
                    <Num label="Back/front, m" value={item.z} step={0.1} onCommit={(v) => v != null && setItem(item.id, { z: v })} />
                    <button type="button" disabled={busy} aria-label={`Turn ${kind.label}`} title="Turn a quarter" onClick={() => setItem(item.id, { turn: ((item.turn + 90) % 360) as RoomItem['turn'] })} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-fg"><RotateCw className="size-3.5" /></button>
                    <button type="button" disabled={busy} aria-label={`Remove ${kind.label}`} title="Remove" onClick={() => onChange({ ...room, items: room.items.filter((i) => i.id !== item.id) })} className="grid size-8 shrink-0 place-items-center rounded-md border border-fg/15 text-fg-muted hover:bg-fg/8 hover:text-fg"><Trash2 className="size-3.5" /></button>
                  </div>
                  {kind.cools && (
                    <div className="mt-1.5"><Num label="Cooling capacity from its datasheet, kW" value={item.capacity_w ? item.capacity_w / 1000 : null} step={0.1} min={0.1} placeholder="not entered" onCommit={(v) => setItem(item.id, { capacity_w: v ? v * 1000 : null })} /></div>
                  )}
                  {problem && <p className="mt-1.5 flex items-center gap-1 text-[11px] text-danger"><AlertTriangle className="size-3" /> It {problem}</p>}
                </fieldset>
              );
            })}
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
      className="glass-strong absolute right-3 top-3 z-20 flex max-h-[calc(100%-96px)] w-[340px] flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg">
      {body}
    </section>
  );
}
