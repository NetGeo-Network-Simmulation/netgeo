import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Boxes, CheckCircle2, ChevronDown, Cpu, Fan, Loader2, Network, PlugZap, Server, Trash2, X, Zap } from 'lucide-react';
import {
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
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { cn } from '@/lib/cn';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';

export type HardwareTarget = { kind: 'slot'; id: string } | { kind: 'cage'; id: string };
type Target = HardwareTarget;
/** Width of the docked panel: a list beside the racks, not over them. */
export const HARDWARE_PANEL_WIDTH = 380;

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

const WORDS: Record<string, string> = {
  psu: 'Power supply', fan: 'Fan', nm: 'Network module', nim: 'Network module', svc: 'Service slot', ctl: 'Control board', lc: 'Line card', rsp: 'Route processor',
  ocp: 'OCP network card', pim: 'Plug-in module', lt: 'Line termination', nt: 'Network termination', mgmt: 'Management', upl: 'Uplink module', fabric: 'Fabric card',
};
/** `psu2` reads as "Power supply 2"; a name without a plain word keeps its own. */
export function slotLabel(id: string): string {
  const m = /^([a-z]+)-?(\d+|[a-z])?$/.exec(id), word = m && WORDS[m[1]!];
  return word ? `${word}${m[2] ? ` ${m[2].toUpperCase()}` : ''}` : id.toUpperCase();
}

interface Props {
  node: NodeModel | null;
  deviceType?: DeviceType;
  racks: Rack[];
  projectId: string;
  onClose: () => void;
  /** The bay or cage being worked on; the scene outlines it and turns to it. Kept here when the caller does not. */
  target?: Target | null;
  onTarget?: (target: Target | null) => void;
}

export function ModuleHardwarePanel({ node, deviceType, racks, projectId, onClose, target: given, onTarget }: Props) {
  const queryClient = useQueryClient();
  const [own, setOwn] = useState<Target | null>(null);
  const target = given === undefined ? own : given;
  const setTarget = (next: Target | null) => { setOwn(next); onTarget?.(next); };
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [pendingRemove, setPendingRemove] = useState<{ target: Target; part: string } | null>(null);
  const [pendingReplace, setPendingReplace] = useState<{ old: string; part: string } | null>(null);
  const dock = useDock('plant-modules', {
    mode: 'docked',
    rect: { x: Math.max(12, window.innerWidth - 432), y: 72, w: 420, h: Math.max(320, Math.min(640, window.innerHeight - 152)) },
  });
  useEffect(() => { setShowAll(false); setMessage(null); }, [node?.id, target?.kind, target?.id]);
  useEffect(() => { setOwn(null); }, [node?.id]);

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
  const powerQueries = useQueries({
    queries: racks.map((rack) => ({
      queryKey: ['rack-power', rack.id],
      queryFn: () => modulesApi.rackPower(rack.id),
    })),
  });

  const catalogByPart = useMemo(() => new Map((catalog.data ?? []).map((module) => [module.part, module])), [catalog.data]);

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
  const name = (part: string) => catalogByPart.get(part)?.display_name || part;
  const installing = useRef(false);
  const install = useMutation({
    mutationFn: ({ part, replace }: { part: string; replace: boolean }) => modulesApi.install(node!.id, { part, ...targetParams(target!), ...(replace ? { replace } : {}) }),
    onSuccess: async ({ node: updated }, { part }) => { updateNode(updated); setMessage({ text: `${name(part)} installed.`, ok: true }); await refresh(); },
    onError: (error) => setMessage({ text: apiMessage(error), ok: false }),
  });
  const remove = useMutation({
    mutationFn: (from: { target: Target; part: string }) => modulesApi.remove(node!.id, targetParams(from.target)),
    onSuccess: async ({ node: updated }, { part }) => { updateNode(updated); setMessage({ text: `${name(part)} removed.`, ok: true }); await refresh(); },
    onError: (error) => setMessage({ text: apiMessage(error), ok: false }),
  });
  const put = (part: string, replace: boolean) => {
    if (installing.current) return; // a second click while the first is in flight would 409 "already holds" over the success message
    setMessage(null);
    installing.current = true;
    install.mutate({ part, replace }, { onSettled: () => { installing.current = false; } });
  };

  const slots: ModuleStateSlot[] = state.data?.slots ?? deviceType?.slots?.map((slot) => {
    // Before the node's module state loads, show what an untouched node ships with (backend default_installed), not EMPTY.
    const part = (slot as { default_module?: string }).default_module ?? null;
    return { ...slot, state: part ? ('installed' as const) : ('empty' as const), part, consumed_by: null };
  }) ?? [];
  const cages = state.data?.cages ?? [];
  const held = (target?.kind === 'slot' ? slots.find((s) => s.id === target.id)?.part : cages.find((c) => c.port === target?.id)?.part) ?? null;
  const busy = install.isPending || remove.isPending;
  // Slot parts: only ones that fit (RC4 F15: other vendors' locked PSUs used to lead the list), the chassis vendor's own
  // plus vendor-neutral or host-listed ones; fitting and own-vendor parts first. "Show all" lifts the filter; cages keep
  // every optic so a vendor lock is explained, not hidden.
  const vendor = deviceType?.vendor?.toLowerCase();
  const ownVendor = (row: CompatibleModule) => !!vendor && row.module.vendor?.toLowerCase() === vendor;
  const rows = (compatible.data ?? []).filter((row) => row.module.part !== held || !row.ok);
  const parts = rows.filter((row) => showAll || target?.kind === 'cage' || (row.ok && (!vendor
    || !row.module.vendor || ownVendor(row) || (row.module.compatible_hosts ?? []).length > 0)))
    .sort((a, b) => Number(!a.ok) - Number(!b.ok) || Number(!ownVendor(a)) - Number(!ownVendor(b)));
  const hidden = rows.length - parts.length;
  const power = state.data?.power;

  /** The only supply in it: taking it out switches the device off. */
  const lastSupply = target?.kind === 'slot' && /^psu/.test(target.id) && (power?.psu_installed ?? 0) <= 1;
  const choose = (next: Target) => setTarget(target?.kind === next.kind && target.id === next.id ? null : next);
  /** Everything that can be done in the chosen bay or cage, right below it. */
  const work = target && (
    <div className="space-y-2 border-t border-fg/10 p-2.5" data-testid="bay-work">
      {held && (
        <button type="button" disabled={busy} aria-label={`Remove ${held}`} onClick={() => setPendingRemove({ target, part: held })}
          className="flex w-full items-center justify-center gap-1.5 rounded-md border border-danger/30 px-2 py-1.5 text-xs text-danger hover:bg-danger/10 disabled:opacity-40">
          {remove.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" />} Take out
        </button>
      )}
      {message && <p role="status" className={cn('rounded-md border px-2 py-1.5 text-xs', message.ok ? 'border-success/25 bg-success/10 text-success' : 'border-warning/25 bg-warning/10 text-fg/80')}>{message.text}</p>}
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-[11px] font-medium text-fg/60">{held ? 'Replace with' : 'Fits here'}</h4>
        {(hidden > 0 || showAll) && (
          <label className="flex items-center gap-1.5 text-[10px] text-fg/55">
            <input type="checkbox" className="h-3.5 w-3.5 accent-accent" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />
            Show all vendors{hidden > 0 ? ` (+${hidden} hidden)` : ''}
          </label>
        )}
      </div>
      {compatible.isLoading ? <p role="status" className="text-xs text-fg/50">Checking what fits…</p>
        : parts.length ? parts.map((row) => (
          <PartRow key={row.module.part} row={row} busy={busy} running={install.isPending && install.variables?.part === row.module.part} replace={!!held}
            onInstall={() => (held && lastSupply ? setPendingReplace({ old: held, part: row.module.part }) : put(row.module.part, !!held))} />
        )) : <p className="text-xs text-fg/50">{held ? 'No other part fits here.' : 'No part in the enabled packs fits here.'}</p>}
    </div>
  );

  const content = (
    <>
      <header data-dock-drag className="flex items-center gap-2.5 border-b border-fg/10 px-3 py-2.5">
        <div className="grid size-8 shrink-0 place-items-center rounded-lg bg-fg/10 text-fg"><Boxes className="size-4" /></div>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold text-fg">{node ? node.name : 'Modules and power'}</h2>
          <p className="truncate text-[11px] text-fg/55">{node ? deviceType?.name ?? node.device_type_id ?? 'custom device' : 'Click a device in the rack'}</p>
        </div>
        <div className="flex items-center gap-0.5">
          {dock.mode === 'floating' && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={dock.mode} onChange={dock.setMode} edge="right" />
          <button type="button" onClick={onClose} aria-label="Close modules panel" className="grid size-7 place-items-center rounded-md text-fg/55 hover:bg-fg/10 hover:text-fg">
            <X className="size-4" />
          </button>
        </div>
      </header>

      <div className="ng-scroll min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        {!node ? (
          <p className="rounded-lg border border-fg/10 bg-fg/5 p-3 text-xs text-fg/65">Click a device in the rack. Its module bays are outlined there and listed here.</p>
        ) : !node.device_type_id ? (
          <p className="rounded-lg border border-warning/25 bg-warning/10 p-3 text-xs text-fg/75">A custom device has no slot definition from a device pack.</p>
        ) : (
          <>
            {state.isLoading && <p role="status" className="text-xs text-fg/55">Loading modules…</p>}
            {state.isError && <p role="alert" className="rounded-lg border border-danger/25 bg-danger/10 p-3 text-xs text-danger">{apiMessage(state.error)}</p>}
            {power && power.psu_state !== 'n/a' && (
              <p data-testid="power-state" className={cn('flex items-center gap-1.5 text-xs', power.powered ? 'text-fg/65' : 'font-medium text-danger')}>
                <PlugZap className="size-3.5" />
                {power.powered ? `${power.psu_installed}/${power.psu_bays} PSU · ${power.psu_state === 'ok' ? 'redundant' : 'not redundant'}` : 'No power'}
                {power.fans_required ? ` · ${power.fans_installed}/${power.fans_required} fans` : ''}
              </p>
            )}

            <section aria-labelledby="module-slots-heading">
              <h3 id="module-slots-heading" className="mb-1.5 text-[11px] font-medium text-fg/55">Module bays</h3>
              {slots.length ? (
                <ul className="space-y-1.5">
                  {slots.map((slot) => {
                    const active = target?.kind === 'slot' && target.id === slot.id;
                    return (
                      <li key={slot.id} className={cn('overflow-hidden rounded-lg border', active ? 'border-accent bg-fg/5' : 'border-fg/12')}>
                        <SlotRow slot={slot} module={slot.part ? catalogByPart.get(slot.part) : undefined} active={active} onSelect={() => choose({ kind: 'slot', id: slot.id })} />
                        {active && work}
                      </li>
                    );
                  })}
                </ul>
              ) : <p className="text-xs text-fg/50">Fixed device, nothing to swap.</p>}
            </section>

            {cages.length > 0 && (
              <section aria-labelledby="module-cages-heading">
                <h3 id="module-cages-heading" className="mb-1.5 text-[11px] font-medium text-fg/55">Transceiver cages, {cages.filter((c) => c.part).length} of {cages.length} filled</h3>
                <div className="grid grid-cols-6 gap-1">
                  {cages.map((cage) => (
                    <CageChip key={cage.port} cage={cage} active={target?.kind === 'cage' && target.id === cage.port} onSelect={() => choose({ kind: 'cage', id: cage.port })} />
                  ))}
                </div>
                {target?.kind === 'cage' && (
                  <div className="mt-1.5 overflow-hidden rounded-lg border border-accent bg-fg/5">
                    <p className="px-2.5 pt-2 text-xs text-fg/85"><span className="font-mono">{target.id}</span>{', '}{held ? <>{held}{catalogByPart.get(held)?.pmd ? `, ${catalogByPart.get(held)!.pmd}` : ''}</> : 'empty cage'}</p>
                    {work}
                  </div>
                )}
              </section>
            )}

            {state.data?.warnings.length ? (
              <div className="rounded-lg border border-warning/25 bg-warning/10 p-2.5 text-xs text-fg/75">
                <p className="mb-1 flex items-center gap-1.5 font-medium text-warning"><AlertTriangle className="size-3.5" />Hardware warnings</p>
                {state.data.warnings.map((warning) => <p key={warning}>{warning}</p>)}
              </div>
            ) : null}
          </>
        )}

        <details open={!node} className="group border-t border-fg/10 pt-3">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 text-[11px] font-medium text-fg/60 hover:text-fg"><ChevronDown className="size-3.5 -rotate-90 transition-transform group-open:rotate-0" />Rack power and heat</summary>
          <div className="mt-2 space-y-2">
            {racks.map((rack, index) => <PowerCard key={rack.id} rack={rack} query={powerQueries[index]!} />)}
            {!racks.length && <p className="text-xs text-fg/50">No racks on this site.</p>}
          </div>
        </details>
      </div>
      {pendingRemove && (
        // RC4 F22: pulling a PSU can power the device off, so removal asks first.
        <ConfirmDialog
          title={`Take out ${pendingRemove.part}?`}
          message={`${pendingRemove.part} comes out of ${slotLabel(pendingRemove.target.id)} on ${node?.name ?? 'this device'}. Removing a power supply can power the device off.`}
          confirmLabel="Remove"
          danger
          onConfirm={() => { remove.mutate(pendingRemove); setPendingRemove(null); }}
          onCancel={() => setPendingRemove(null)}
        />
      )}
      {pendingReplace && target && (
        <ConfirmDialog
          title={`Replace ${pendingReplace.old}?`}
          message={`${name(pendingReplace.part)} takes its place in ${slotLabel(target.id)} on ${node?.name ?? 'this device'}. It is the only power supply, so the device goes off while the parts change places.`}
          confirmLabel="Replace"
          onConfirm={() => { put(pendingReplace.part, true); setPendingReplace(null); }}
          onCancel={() => setPendingReplace(null)}
        />
      )}
    </>
  );

  if (dock.mode === 'floating') {
    return (
      <FloatingWindow label="Modules" rect={dock.rect} onRect={dock.setRect} collapsed={dock.collapsed} onClose={onClose} panel="plant-modules">
        {content}
      </FloatingWindow>
    );
  }
  return (
    <aside
      aria-label="Device physical hardware"
      data-occupant
      data-panel="plant-modules"
      data-docked="right"
      style={{ width: HARDWARE_PANEL_WIDTH }}
      className="glass-strong absolute bottom-16 right-3 top-3 z-20 flex max-w-[calc(100%-24px)] flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg"
    >
      {content}
    </aside>
  );
}

function SlotRow({ slot, module, active, onSelect }: { slot: ModuleStateSlot; module?: ModuleType; active: boolean; onSelect: () => void }) {
  const consumed = slot.state === 'consumed', Icon = moduleIcon(slot.accepts[0] ?? '');
  return (
    <button type="button" disabled={consumed} onClick={onSelect} aria-expanded={active}
      className={cn('flex w-full items-center gap-2.5 px-2.5 py-2 text-left transition-colors hover:bg-fg/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60', consumed && 'cursor-not-allowed opacity-50')}>
      <Icon className={cn('size-4 shrink-0', active ? 'text-accent' : 'text-fg/50')} aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-1.5 text-xs font-medium text-fg/90">{slotLabel(slot.id)}<span className="font-mono text-[10px] font-normal text-fg/45">{slot.id}{slot.position ? `, ${slot.position}` : ''}</span></span>
        <span className={cn('block truncate text-[11px]', slot.part ? 'text-fg/65' : 'text-fg/45')} title={slot.part ?? undefined}>
          {slot.part ? <>{slot.part}{module?.ports.length ? `, ${modulePorts(module)}` : ''}</> : consumed ? `Taken by ${slot.consumed_by}` : 'Empty'}
        </span>
      </span>
      <span className={cn('size-2 shrink-0 rounded-full', slot.part ? 'bg-success' : 'border border-fg/30')} aria-hidden />
    </button>
  );
}

/** The part of a port name that tells it from its neighbours: `HundredGigE1/0/12` shows as 12. */
const shortPort = (port: string) => /([^/:]+)$/.exec(port)?.[1]?.replace(/^\D+(?=\d)/, '') || port;

function CageChip({ cage, active, onSelect }: { cage: ModuleStateCage; active: boolean; onSelect: () => void }) {
  return (
    <button type="button" onClick={onSelect} aria-pressed={active} aria-label={`${cage.port}, ${cage.part ?? 'empty'}`} title={`${cage.port}, ${cage.cage}, ${cage.part ?? 'empty'}`}
      className={cn('grid h-7 place-items-center rounded border font-mono text-[10px] tabular-nums transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60',
        active ? 'border-accent text-fg' : 'border-fg/15 text-fg/60 hover:border-fg/40', cage.part && 'bg-fg/15 text-fg')}>
      {shortPort(cage.port)}
    </button>
  );
}

function PartRow({ row, busy, running, replace, onInstall }: { row: CompatibleModule; busy: boolean; running: boolean; replace: boolean; onInstall: () => void }) {
  const Icon = moduleIcon(row.module.category);
  const reason = row.reason || (row.code ? errorCopy[row.code] : undefined);
  return (
    <div className={cn('flex items-center gap-2 rounded-md border px-2 py-1.5', row.ok ? 'border-fg/12 bg-fg/5' : 'border-fg/8 opacity-55')} title={reason}>
      <Icon className="size-4 shrink-0 text-fg/45" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="truncate text-xs font-medium text-fg/85">{row.module.display_name || row.module.part}</p>
        <p className="truncate font-mono text-[10px] text-fg/50">{row.module.part}{reason ? `, ${reason}` : row.module.ports.length ? `, ${modulePorts(row.module)}` : ''}</p>
      </div>
      <button type="button" disabled={!row.ok || busy} onClick={onInstall} className="flex min-h-8 items-center gap-1 rounded-md border border-fg/20 px-2 text-[11px] font-medium text-fg/75 hover:border-fg/45 hover:text-fg disabled:cursor-not-allowed disabled:opacity-40">
        {running && <Loader2 className="size-3 animate-spin" />}{replace ? 'Replace' : 'Install'}
      </button>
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
        {report.redundancy.insufficient > 0 ? <span className="flex items-center gap-1 text-[10px] text-danger"><AlertTriangle className="size-3" />Insufficient PSU</span> : report.redundancy.redundant > 0 && <span className="flex items-center gap-1 text-[10px] text-success"><CheckCircle2 className="size-3" />{report.redundancy.redundant} redundant</span>}
        {(report.redundancy.off ?? 0) > 0 ? <span className="flex items-center gap-1 text-[10px] text-danger"><AlertTriangle className="size-3" />{report.redundancy.off} no power</span> : null}
      </div>
      {(report.power_domain_mismatches?.length ?? 0) > 0 && (
        <div role="alert" className="mt-2 rounded-md border border-danger/25 bg-danger/8 p-2 text-[10px] text-danger">
          {report.power_domain_mismatches!.map((item) => <p key={`${item.node_id}-${item.psu_slot}`}>{item.message}. No power connection was made.</p>)}
        </div>
      )}
      <div className="mt-3 grid grid-cols-2 gap-2 font-mono tabular-nums">
        <div className="rounded-md bg-recess/35 p-2"><p className="text-[10px] text-fg/40">Typical</p><p className="mt-0.5 text-sm text-fg/85">{report.lower_bound?.typical_w && 'at least '}{report.totals.typical_w} W</p><p className="text-[10px] text-fg/45">{report.totals.typical_btu_h} BTU/h</p></div>
        <div className="rounded-md bg-recess/35 p-2"><p className="text-[10px] text-fg/40">Maximum</p><p className="mt-0.5 text-sm text-fg/85">{report.lower_bound?.max_w && 'at least '}{report.totals.max_w} W</p><p className="text-[10px] text-fg/45">{report.totals.max_btu_h} BTU/h</p></div>
      </div>
      {(report.dc_supply?.length ?? 0) > 0 && (
        <div className="mt-2 rounded-md bg-recess/35 p-2 text-[10px] text-fg/60">
          <p className="text-fg/40">DC power (-48 V)</p>
          {report.dc_supply!.map((s) => (
            <p key={`${s.side}-${s.source}`} className="mt-0.5 text-fg/80">
              {s.side} from {s.source_id ? `${s.source}${s.rack_id === report.rack_id ? ' in this rack' : s.rack ? ` in ${s.rack}` : ''}` : 'the building DC panel (no rectifier on this site)'}
            </p>
          ))}
          <p className="mt-1" title="Current at 48 V. Breaker at least 1.5 times that (ETSI EN 300 132-2, clause 4.6).">
            {report.dc_supply![0]!.lower_bound
              ? 'Draw not published for every device: cables sized for the 160 A input of the distribution unit'
              : `${report.dc_supply![0]!.load_a} A, breaker from ${report.dc_supply![0]!.protection_min_a} A`}
          </p>
        </div>
      )}
      {!!report.mass_unpublished && <p className="mt-2 text-[10px] text-fg/55">Weight not published for {report.mass_unpublished} of {report.node_count} devices: the rack weighs more than the sum.</p>}
      {report.unknown_count > 0 && (
        <details className="mt-2 text-[10px] text-warning">
          <summary className="cursor-pointer">{report.unknown_count} wattage figures unknown (not zero)</summary>
          <ul className="mt-1 space-y-0.5 pl-4 text-fg/55">{report.unknown.map((item, index) => <li key={`${item.node_id}-${item.item}-${item.field}-${index}`} className="list-disc">{item.node ?? item.item ?? 'device'}, {item.field}: {item.reason}</li>)}</ul>
        </details>
      )}
    </article>
  );
}
