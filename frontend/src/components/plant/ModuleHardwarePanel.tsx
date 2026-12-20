import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Cpu,
  Fan,
  Network,
  PlugZap,
  Server,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import {
  deviceTypesApi,
  modulesApi,
  type ApiError,
  type CompatibleModule,
  type DeviceType,
  type ModuleStateCage,
  type ModuleStateSlot,
  type ModuleType,
  type RackPowerReport,
} from '@/api/client';
import type { NodeModel, Rack, Topology } from '@/api/types';
import { DevicePreview3D } from '@/components/library/DevicePreview3D';
import { chassisFamilyForType } from '@/lib/three/bootAssets';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { cn } from '@/lib/cn';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';

type Target = { kind: 'slot'; id: string } | { kind: 'cage'; id: string };
/** Plant's left action column ends at 436px; leave the same 12px gutter as every other panel. */
export const HARDWARE_PANEL_LEFT = 448;

const errorCopy: Record<string, string> = {
  host_incompatible: 'This part is locked to another vendor or model.',
  slot_occupied: 'The slot is occupied. Remove the old module first.',
  wrong_category: 'This module category does not fit this slot.',
  form_factor_mismatch: 'The module form factor does not match.',
  width_mismatch: 'The module is wider than the slot.',
  lanes_exceeded: 'The module needs more PCIe lanes than the slot provides.',
  consumes_unavailable: 'The module needs an adjacent slot that is not free.',
  cage_mismatch: 'The optic form factor does not match the cage.',
  speed_exceeds_cage: 'The optic is faster than the cage supports.',
  port_occupied: 'The cage already holds a transceiver.',
  ports_in_use: 'The module ports are cabled. Unplug the cables before removing the module.',
};

function apiMessage(error: unknown): string {
  const value = error as ApiError;
  return (typeof value.code === 'string' && errorCopy[value.code]) || value.message || 'Could not save the hardware change.';
}

function targetParams(target: Target) {
  return target.kind === 'slot' ? { slot_id: target.id } : { port: target.id };
}

function modulePorts(module: ModuleType | undefined): string {
  if (!module?.ports.length) return 'no ports';
  return module.ports
    .map((port) => `${port.count ?? 1}× ${port.type ?? 'port'}${port.speed_mbps ? ` ${port.speed_mbps / 1000}G` : ''}`)
    .join(', ');
}

function moduleIcon(category: string) {
  if (category === 'psu') return PlugZap;
  if (category === 'fan') return Fan;
  if (category.startsWith('nic')) return Network;
  if (['transceiver', 'dac', 'aoc'].includes(category)) return Zap;
  return Cpu;
}

interface Props {
  node: NodeModel | null;
  deviceType?: DeviceType;
  racks: Rack[];
  projectId: string;
  onClose: () => void;
}

export function ModuleHardwarePanel({ node, deviceType, racks, projectId, onClose }: Props) {
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<Target | null>(null);
  const [dragPart, setDragPart] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [pendingRemove, setPendingRemove] = useState<{ target: Target; part: string } | null>(null);
  const dock = useDock('plant-hardware', {
    mode: 'docked',
    rect: {
      x: HARDWARE_PANEL_LEFT,
      y: 76,
      w: Math.max(280, Math.min(820, window.innerWidth - HARDWARE_PANEL_LEFT - 12)),
      h: Math.max(300, Math.min(760, window.innerHeight - 152)),
    },
  });
  useEffect(() => {
    setTarget(null);
    setShowAll(false);
    setDragPart(null);
    setMessage(null);
  }, [node?.id]);

  const catalog = useQuery({ queryKey: ['module-types'], queryFn: () => modulesApi.list(), staleTime: Infinity });
  const state = useQuery({
    queryKey: ['node-modules', node?.id],
    queryFn: () => modulesApi.state(node!.id),
    enabled: Boolean(node?.device_type_id),
  });
  const compatible = useQuery({
    queryKey: ['compatible-modules', node?.id, target?.kind, target?.id],
    queryFn: () => modulesApi.compatible(node!.id, targetParams(target!)),
    enabled: Boolean(node && target),
  });
  // What fits each slot of the bare device type is the server's call (no node needed), not a client re-derivation.
  const slotFits = useQueries({
    queries: (deviceType?.slots ?? []).map((slot) => ({
      queryKey: ['device-type-modules', deviceType!.id, slot.id],
      queryFn: () => deviceTypesApi.compatibleModules(deviceType!.id, { slot_id: slot.id }),
      staleTime: 60_000,
    })),
  });
  const powerQueries = useQueries({
    queries: racks.map((rack) => ({
      queryKey: ['rack-power', rack.id],
      queryFn: () => modulesApi.rackPower(rack.id),
    })),
  });

  const catalogByPart = useMemo(
    () => new Map((catalog.data ?? []).map((module) => [module.part, module])),
    [catalog.data],
  );

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['node-modules', node?.id] }),
      // slot occupancy changed: every cached compatibility list for this node is stale (else "already holds" after a removal)
      queryClient.invalidateQueries({ queryKey: ['compatible-modules', node?.id] }),
      queryClient.invalidateQueries({ queryKey: ['topology', projectId] }),
      queryClient.invalidateQueries({ queryKey: ['rack-power'] }),
    ]);
  };
  const updateNode = (updated: NodeModel) => queryClient.setQueryData<Topology>(
    ['topology', projectId],
    (current) => current ? { ...current, nodes: current.nodes.map((item) => item.id === updated.id ? updated : item) } : current,
  );
  const installing = useRef(false);
  const install = useMutation({
    mutationFn: (part: string) => modulesApi.install(node!.id, { part, ...targetParams(target!) }),
    onSuccess: async ({ node: updated }) => { updateNode(updated); setTarget(null); setMessage('Hardware installed. Node ports and rack budget updated.'); await refresh(); },
    onError: (error) => setMessage(apiMessage(error)),
  });
  const remove = useMutation({
    mutationFn: (removeTarget: Target) => modulesApi.remove(node!.id, targetParams(removeTarget)),
    onSuccess: async ({ node: updated }) => { updateNode(updated); setMessage('Hardware removed.'); await refresh(); },
    onError: (error) => setMessage(apiMessage(error)),
  });

  const installPart = (part: string) => {
    if (installing.current) return; // a second click/drop while the first is in flight would 409 "already holds" over the success message
    const row = compatible.data?.find((item) => item.module.part === part);
    if (!target || !row?.ok) {
      setMessage(row?.reason || (row?.code ? errorCopy[row.code] : undefined) || 'Pick a compatible target first.');
      return;
    }
    setMessage(null);
    installing.current = true;
    install.mutate(part, { onSettled: () => { installing.current = false; } });
  };
  const drop = (event: DragEvent, next: Target) => {
    event.preventDefault();
    setTarget(next);
    const part = event.dataTransfer.getData('text/netgeo-module') || dragPart;
    const row = compatible.data?.find((item) => item.module.part === part);
    // Compatibility belongs to the selected target. Requiring one click before
    // drag also gives keyboard users the same explicit target/picker sequence.
    if (target?.kind !== next.kind || target.id !== next.id) {
      setMessage('Target selected. Drag the part again once the compatibility list loads.');
      return;
    }
    if (part && row?.ok) installPart(part);
    else setMessage(row?.reason || (row?.code ? errorCopy[row.code] : undefined) || 'This part does not fit this target.');
  };

  const slots: ModuleStateSlot[] = state.data?.slots ?? deviceType?.slots?.map((slot) => {
    // Before the node's module state loads, show what an untouched node ships with (backend default_installed), not EMPTY.
    const part = (slot as { default_module?: string }).default_module ?? null;
    return { ...slot, state: part ? ('installed' as const) : ('empty' as const), part, consumed_by: null };
  }) ?? [];
  const cages = state.data?.cages ?? [];
  const busy = install.isPending || remove.isPending;
  // Slot parts: only ones that fit (RC4 F15: other vendors' locked PSUs used to lead the list), the chassis vendor's own
  // plus vendor-neutral or host-listed ones; fitting and own-vendor parts first. "Show all" lifts the filter; cages keep
  // every optic so a vendor lock is explained, not hidden.
  const vendor = deviceType?.vendor?.toLowerCase();
  const own = (row: CompatibleModule) => !!vendor && row.module.vendor?.toLowerCase() === vendor;
  const parts = (compatible.data ?? []).filter((row) => showAll || target?.kind === 'cage' || (row.ok && (!vendor
    || !row.module.vendor || own(row) || (row.module.compatible_hosts ?? []).length > 0)))
    .sort((a, b) => Number(!a.ok) - Number(!b.ok) || Number(!own(a)) - Number(!own(b)));
  const hidden = (compatible.data?.length ?? 0) - parts.length;
  const power = state.data?.power;

  const staticParts = [...new Map(slotFits.flatMap((query) => query.data ?? []).map((row) => [row.module.part, row.module] as const)).values()];

  const content = (
    <>
      <header data-dock-drag className="flex items-center gap-3 border-b border-fg/10 px-4 py-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-fg/10 text-fg"><Boxes className="size-4.5" /></div>
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-fg">Device hardware</h2>
          <p className="truncate text-[11px] text-fg/50">{node ? `${node.name}, ${deviceType?.name ?? node.device_type_id ?? 'custom device'}` : 'Select a device to manage modules'}</p>
        </div>
        <div className="flex items-center gap-1">
          {dock.mode === 'floating' && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={dock.mode} onChange={dock.setMode} edge="right" />
          <button type="button" onClick={onClose} aria-label="Close modules panel" className="grid size-9 place-items-center rounded-lg text-fg/55 hover:bg-fg/10 hover:text-fg">
            <X className="size-4" />
          </button>
        </div>
      </header>

      <div className="ng-scroll min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        {!node ? (
          <div className="rounded-lg border border-fg/10 bg-fg/5 p-4 text-sm text-fg/60">Click a device in the rack to see its slots and cages.</div>
        ) : !node.device_type_id ? (
          <div className="rounded-lg border border-warning/25 bg-warning/10 p-4 text-sm text-fg/70">A custom device has no slot definition from a device pack.</div>
        ) : (
          <div className="grid min-h-[360px] grid-cols-[240px_minmax(0,1fr)] gap-4 max-[1279px]:grid-cols-[210px_minmax(0,1fr)]">
            <section aria-labelledby="physical-compatible-heading" className="min-w-0 rounded-xl border border-fg/10 bg-recess/20 p-3">
              <h3 id="physical-compatible-heading" className="text-[11px] font-medium text-fg/45">
                {target ? `Compatible parts, ${target.id}` : 'Compatible modules'}
              </h3>
              {target ? (
                compatible.isLoading ? <p role="status" className="mt-3 text-xs text-fg/50">Checking compatibility…</p> : (
                  <div className="mt-2 space-y-1.5">
                    {(hidden > 0 || showAll) && (
                      <label className="flex items-center gap-2 text-[10px] text-fg/55">
                        <input type="checkbox" className="h-4 w-4 accent-accent" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />
                        Show all vendors{hidden > 0 ? ` (+${hidden} hidden)` : ''}
                      </label>
                    )}
                    {parts.map((row) => (
                      <PartRow
                        key={row.module.part}
                        row={row}
                        busy={busy}
                        onDragStart={(event) => { event.dataTransfer.setData('text/netgeo-module', row.module.part); setDragPart(row.module.part); }}
                        onInstall={() => installPart(row.module.part)}
                      />
                    ))}
                    {!parts.length && <p className="rounded-lg border border-fg/10 p-3 text-xs text-fg/45">No parts for this target.</p>}
                  </div>
                )
              ) : slotFits.some((query) => query.isLoading) ? <p role="status" className="mt-3 text-xs text-fg/45">Loading modules…</p> : staticParts.length ? (
                <>
                  <ul className="mt-2 space-y-1.5">
                    {staticParts.map((module) => <li key={module.part} className="rounded-lg border border-fg/10 bg-fg/5 p-2"><p className="truncate text-xs font-medium text-fg/80">{module.display_name || module.part}</p><p className="mt-0.5 truncate font-mono text-[10px] text-fg/40">{module.part}, {modulePorts(module)}</p></li>)}
                  </ul>
                  <p className="mt-2 text-[10px] text-fg/40">Pick a slot or cage, then drag a part onto it.</p>
                </>
              ) : <p className="mt-3 text-xs leading-relaxed text-fg/45">Fixed configuration, no compatible field modules.</p>}
            </section>

            <section aria-labelledby="physical-faceplate-heading" className="min-w-0 space-y-4">
              <h3 id="physical-faceplate-heading" className="sr-only">Device faceplate</h3>
              {deviceType ? (
                <>
                  <DevicePreview3D family={chassisFamilyForType(deviceType)} label={deviceType.name} fidelity={deviceType.fidelity} />
                  <div className="rounded-xl border border-fg/10 bg-fg/5 p-3">
                    <p className="text-xs font-semibold text-fg/85">{deviceType.vendor ?? 'NetGeo'}, {deviceType.name}</p>
                    <p className="mt-1 text-xs leading-relaxed text-fg/55">{deviceType.description || 'No physical description is available for this SKU.'}</p>
                  </div>
                </>
              ) : <div className="rounded-lg border border-warning/25 bg-warning/10 p-4 text-sm text-fg/70">This device has no physical definition in a device pack.</div>}

              {state.isLoading ? (
                <p role="status" className="text-sm text-fg/55">Memuat hardware…</p>
              ) : state.isError ? (
                <p role="alert" className="rounded-lg border border-danger/25 bg-danger/10 p-3 text-sm text-danger">{apiMessage(state.error)}</p>
              ) : null}

              <section aria-labelledby="module-slots-heading">
                <div className="mb-2 flex items-center justify-between">
                  <h3 id="module-slots-heading" className="text-[11px] font-medium text-fg/45">Slots</h3>
                  <span className="text-[10px] text-fg/40">Click a target, then drag a part</span>
                </div>
                {slots.length ? (
                  <div className="grid grid-cols-2 gap-2">
                    {slots.map((slot) => (
                      <SlotTarget
                        key={slot.id}
                        slot={slot}
                        module={slot.part ? catalogByPart.get(slot.part) : undefined}
                        active={target?.kind === 'slot' && target.id === slot.id}
                        busy={busy}
                        onSelect={() => { setTarget({ kind: 'slot', id: slot.id }); setMessage(null); }}
                        onDrop={(event) => drop(event, { kind: 'slot', id: slot.id })}
                        onRemove={() => slot.part && setPendingRemove({ target: { kind: 'slot', id: slot.id }, part: slot.part })}
                      />
                    ))}
                  </div>
                ) : <p className="rounded-lg border border-dashed border-fg/15 p-3 text-xs text-fg/45">Fixed device, no module slots.</p>}
              </section>

              <section aria-labelledby="module-cages-heading">
                <h3 id="module-cages-heading" className="mb-2 text-[11px] font-medium text-fg/45">Transceiver cages</h3>
                {cages.length ? (
                  <div className="grid grid-cols-2 gap-2">
                    {cages.map((cage) => (
                      <CageTarget
                        key={cage.port}
                        cage={cage}
                        module={cage.part ? catalogByPart.get(cage.part) : undefined}
                        active={target?.kind === 'cage' && target.id === cage.port}
                        busy={busy}
                        onSelect={() => { setTarget({ kind: 'cage', id: cage.port }); setMessage(null); }}
                        onDrop={(event) => drop(event, { kind: 'cage', id: cage.port })}
                        onRemove={() => cage.part && setPendingRemove({ target: { kind: 'cage', id: cage.port }, part: cage.part })}
                      />
                    ))}
                  </div>
                ) : <p className="rounded-lg border border-dashed border-fg/15 p-3 text-xs text-fg/45">No pluggable cages in the current configuration.</p>}
              </section>

              {power && power.psu_state !== 'n/a' && (
                <p data-testid="power-state" className={cn('flex items-center gap-1.5 text-xs', power.powered ? 'text-fg/60' : 'font-medium text-danger')}>
                  <PlugZap className="size-3.5" />
                  {power.powered ? `${power.psu_installed}/${power.psu_bays} PSU · ${power.psu_state === 'ok' ? 'redundant' : 'not redundant'}` : 'No power'}
                  {power.fans_required ? ` · ${power.fans_installed}/${power.fans_required} fans` : ''}
                </p>
              )}
              {state.data?.warnings.length ? (
                <div className="rounded-lg border border-warning/25 bg-warning/10 p-3 text-xs text-fg/70">
                  <p className="mb-1 flex items-center gap-1.5 font-medium text-warning"><AlertTriangle className="size-3.5" />Hardware warnings</p>
                  {state.data.warnings.map((warning) => <p key={warning}>{warning}</p>)}
                </div>
              ) : null}
            </section>
          </div>
        )}

        {message && <p role="status" className={cn('rounded-lg border p-3 text-xs', message.startsWith('Hardware installed') || message.startsWith('Hardware removed') ? 'border-success/25 bg-success/10 text-success' : 'border-warning/25 bg-warning/10 text-fg/75')}>{message}</p>}

        <section aria-labelledby="rack-power-heading" className="border-t border-fg/10 pt-4">
          <h3 id="rack-power-heading" className="mb-2 text-[11px] font-medium text-fg/45">Rack power & heat</h3>
          <div className="space-y-2">
            {racks.map((rack, index) => <PowerCard key={rack.id} rack={rack} query={powerQueries[index]!} />)}
            {!racks.length && <p className="text-xs text-fg/45">No racks on this site.</p>}
          </div>
        </section>
      </div>
      {pendingRemove && (
        // RC4 F22: pulling a PSU can power the device off, so removal asks first.
        <ConfirmDialog
          title={`Remove ${pendingRemove.part}?`}
          message={`${pendingRemove.part} comes out of ${pendingRemove.target.id} on ${node?.name ?? 'this device'}. Removing a power supply can power the device off.`}
          confirmLabel="Remove"
          danger
          onConfirm={() => { remove.mutate(pendingRemove.target); setPendingRemove(null); }}
          onCancel={() => setPendingRemove(null)}
        />
      )}
    </>
  );

  if (dock.mode === 'floating') {
    return (
      <FloatingWindow
        label="Device hardware"
        rect={dock.rect}
        onRect={dock.setRect}
        collapsed={dock.collapsed}
        onClose={onClose}
        panel="plant-hardware"
      >
        {content}
      </FloatingWindow>
    );
  }
  return (
    <aside
      aria-label="Device physical hardware"
      data-occupant
      data-panel="plant-hardware"
      data-docked="right"
      style={{ left: HARDWARE_PANEL_LEFT }}
      className="glass-strong absolute right-3 top-[76px] z-20 flex max-h-[calc(100%-152px)] max-w-[820px] flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg"
    >
      {content}
    </aside>
  );
}

function SlotTarget({ slot, module, active, busy, onSelect, onDrop, onRemove }: {
  slot: ModuleStateSlot; module?: ModuleType; active: boolean; busy: boolean;
  onSelect: () => void; onDrop: (event: DragEvent) => void; onRemove: () => void;
}) {
  const installed = slot.state === 'installed';
  const consumed = slot.state === 'consumed';
  return (
    <button
      type="button"
      disabled={consumed}
      onClick={onSelect}
      onDragOver={(event) => { if (!consumed) event.preventDefault(); }}
      onDrop={onDrop}
      aria-pressed={active}
      className={cn(
        'group relative min-h-[92px] rounded-lg border p-2.5 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60',
        active ? 'border-fg/40 bg-fg/10' : 'border-fg/15 bg-recess/30 hover:border-fg/30',
        consumed && 'cursor-not-allowed opacity-45',
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[10px] font-semibold uppercase text-fg/55">{slot.id}, {slot.position ?? 'internal'}</span>
        <span className={cn('rounded px-1.5 py-0.5 text-[9px] font-medium uppercase', installed ? 'bg-success/15 text-success' : 'bg-fg/10 text-fg/45')}>{slot.state}</span>
      </div>
      <p className="mt-2 truncate text-xs font-medium text-fg/85" title={slot.part ?? undefined}>{slot.part ?? (consumed ? `oleh ${slot.consumed_by}` : 'Drop module here')}</p>
      {module && <ModulePortPreview module={module} />}
      <p className="mt-1 line-clamp-2 text-[10px] text-fg/45">{module ? modulePorts(module) : `${slot.form_factor ?? slot.slot_type}, ${slot.accepts.join(', ')}`}</p>
      {installed && (
        <span
          role="button"
          tabIndex={0}
          aria-label={`Remove ${slot.part}`}
          onClick={(event) => { event.stopPropagation(); if (!busy) onRemove(); }}
          onKeyDown={(event) => { if ((event.key === 'Enter' || event.key === ' ') && !busy) { event.preventDefault(); onRemove(); } }}
          className="absolute bottom-1.5 right-1.5 grid size-8 place-items-center rounded-md text-fg/35 opacity-0 transition-opacity hover:bg-danger/10 hover:text-danger group-hover:opacity-100 focus:opacity-100"
        ><Trash2 className="size-3.5" /></span>
      )}
    </button>
  );
}

function ModulePortPreview({ module }: { module: ModuleType }) {
  const ports = module.ports.flatMap((port) =>
    Array.from({ length: Math.min(port.count ?? 1, 12) }, (_, index) => ({
      key: `${port.pattern ?? port.type}-${index}`,
      optical: ['sfp', 'sfp+', 'sfp28', 'qsfp'].includes(port.type ?? ''),
    })),
  );
  if (!ports.length) return null;
  return (
    <div className="mt-2 flex max-w-[150px] flex-wrap gap-0.5" aria-label={`${module.part} port preview`}>
      {ports.map((port) => (
        <span key={port.key} className={cn('block h-2.5 border', port.optical ? 'w-3.5 rounded-[2px] border-fg/35 bg-black/35' : 'w-2.5 rounded-sm border-fg/30 bg-fg/10')} />
      ))}
    </div>
  );
}

function CageTarget({ cage, module, active, busy, onSelect, onDrop, onRemove }: {
  cage: ModuleStateCage; module?: ModuleType; active: boolean; busy: boolean;
  onSelect: () => void; onDrop: (event: DragEvent) => void; onRemove: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      onDragOver={(event) => event.preventDefault()}
      onDrop={onDrop}
      aria-pressed={active}
      className={cn('group relative min-h-[84px] rounded-lg border p-2.5 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60', active ? 'border-fg/40 bg-fg/10' : 'border-fg/15 bg-recess/30 hover:border-fg/30')}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-[10px] font-semibold text-fg/60">{cage.port}</span>
        <span className="rounded bg-fg/10 px-1.5 py-0.5 text-[9px] uppercase text-fg/50">{cage.cage}</span>
      </div>
      <div className="mt-2 flex items-center gap-2">
        <span className={cn('h-4 w-7 rounded-sm border-2', cage.part ? 'border-fg/40 bg-fg/15' : 'border-fg/25 bg-black/25')} />
        <span className="truncate text-xs font-medium text-fg/80">{cage.part ?? 'Empty cage'}</span>
      </div>
      <p className="mt-1 text-[10px] text-fg/45">{module?.pmd ?? `${cage.max_speed_mbps / 1000}G max`}</p>
      {cage.part && (
        <span role="button" tabIndex={0} aria-label={`Remove ${cage.part}`} onClick={(event) => { event.stopPropagation(); if (!busy) onRemove(); }} onKeyDown={(event) => { if ((event.key === 'Enter' || event.key === ' ') && !busy) { event.preventDefault(); onRemove(); } }} className="absolute bottom-1.5 right-1.5 grid size-8 place-items-center rounded-md text-fg/35 opacity-0 transition-opacity hover:bg-danger/10 hover:text-danger group-hover:opacity-100 focus:opacity-100"><Trash2 className="size-3.5" /></span>
      )}
    </button>
  );
}

function PartRow({ row, busy, onDragStart, onInstall }: { row: CompatibleModule; busy: boolean; onDragStart: (event: DragEvent<HTMLDivElement>) => void; onInstall: () => void }) {
  const Icon = moduleIcon(row.module.category);
  const reason = row.reason || (row.code ? errorCopy[row.code] : undefined);
  return (
    <div draggable={row.ok && !busy} onDragStart={onDragStart} className={cn('flex items-center gap-2 rounded-lg border px-2.5 py-2', row.ok ? 'cursor-grab border-fg/12 bg-fg/5 active:cursor-grabbing' : 'border-fg/8 bg-fg/[0.025] opacity-45')} title={reason}>
      <Icon className="size-4 shrink-0 text-fg/45" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-xs font-medium text-fg/80">{row.module.display_name || row.module.part}</p>
        <p className="truncate font-mono text-[10px] text-fg/40">{row.module.part}, {reason ?? modulePorts(row.module)}</p>
      </div>
      <button type="button" disabled={!row.ok || busy} onClick={onInstall} className="min-h-9 rounded-md border border-fg/15 px-2 text-[10px] font-medium text-fg/60 hover:border-fg/40 hover:text-fg disabled:cursor-not-allowed disabled:opacity-40">Install</button>
    </div>
  );
}

function PowerCard({ rack, query }: { rack: Rack; query: { data?: RackPowerReport; isLoading: boolean; isError: boolean } }) {
  const report = query.data;
  if (query.isLoading) return <div className="h-20 animate-pulse motion-reduce:animate-none rounded-lg bg-fg/5" />;
  if (query.isError || !report) return <p className="rounded-lg border border-danger/20 p-3 text-xs text-danger">{rack.name}: power data unavailable.</p>;
  const domain = report.power_domain ?? rack.power_domain ?? 'ac';
  const domainLabel = domain === 'dc' ? 'DC · -48 V' : domain.toUpperCase();
  return (
    <article className="rounded-lg border border-fg/12 bg-fg/5 p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2"><Server className="size-4 text-fg/45" /><div><h4 className="text-xs font-medium text-fg/85">{rack.name}</h4><p className="text-[10px] text-fg/40">{report.node_count} devices · {domainLabel}</p></div></div>
        {report.redundancy.insufficient > 0 ? <span className="flex items-center gap-1 text-[10px] text-danger"><AlertTriangle className="size-3" />Insufficient PSU</span> : <span className="flex items-center gap-1 text-[10px] text-success"><CheckCircle2 className="size-3" />{report.redundancy.redundant} redundant</span>}
        {(report.redundancy.off ?? 0) > 0 ? <span className="flex items-center gap-1 text-[10px] text-danger"><AlertTriangle className="size-3" />{report.redundancy.off} no power</span> : null}
      </div>
      {(report.power_domain_mismatches?.length ?? 0) > 0 && (
        <div role="alert" className="mt-2 rounded-md border border-danger/25 bg-danger/8 p-2 text-[10px] text-danger">
          {report.power_domain_mismatches!.map((item) => <p key={`${item.node_id}-${item.psu_slot}`}>{item.message}. No power connection was made.</p>)}
        </div>
      )}
      <div className="mt-3 grid grid-cols-2 gap-2 font-mono tabular-nums">
        <div className="rounded-md bg-recess/35 p-2"><p className="text-[10px] text-fg/40">Typical</p><p className="mt-0.5 text-sm text-fg/85">{report.totals.typical_w} W</p><p className="text-[10px] text-fg/45">{report.totals.typical_btu_h} BTU/h</p></div>
        <div className="rounded-md bg-recess/35 p-2"><p className="text-[10px] text-fg/40">Maximum</p><p className="mt-0.5 text-sm text-fg/85">{report.totals.max_w} W</p><p className="text-[10px] text-fg/45">{report.totals.max_btu_h} BTU/h</p></div>
      </div>
      {report.unknown_count > 0 && (
        <details className="mt-2 text-[10px] text-warning">
          <summary className="cursor-pointer">{report.unknown_count} wattage figures unknown (not zero)</summary>
          <ul className="mt-1 space-y-0.5 pl-4 text-fg/55">{report.unknown.map((item, index) => <li key={`${item.node_id}-${item.item}-${item.field}-${index}`} className="list-disc">{item.node ?? item.item ?? 'device'}, {item.field}: {item.reason}</li>)}</ul>
        </details>
      )}
    </article>
  );
}
