/**
 * ConfigWorkspace — the Config Center. Right inspector
 * for the active project's devices; main area with three tabs: Running config · Diff ·
 * Export. It's the full-workspace sibling of the BottomDrawer's quick Config
 * tab (which stays for topology-scoped peeks).
 *
 * Reuses the existing REST surface — NO new backend:
 *  - `projectsApi.topology(id)` for the device list (shares ['topology', id]),
 *  - `configsApi.forNode(nodeId)` for Running config (same call ConfigViewer uses),
 *  - `configsApi.diff(nodeId)` for the Diff tab (NG-CFG-03 unified diff),
 *  - `configsApi.exportProject / downloadProjectConfigs` for Export (NG-CFG-01).
 *
 * Honest deviations from the clay mock:
 *  - The Diff "Compare: intent vs running" dropdown is a static label. The
 *    backend diffs stored-vs-regenerated only; running-vs-startup / v2-vs-v1
 *    have no endpoint, so a multi-option select would be a lie.
 *  - Side-by-side is reconstructed from the unified diff the API returns (stored
 *    = running/right, regenerated-from-intent = intent/left). Added lines land
 *    left, removed lines right, with gap rows — the faithful split of a unified
 *    diff, not two independently stored full configs.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, Copy, Download, FileCode2, Router, Network, Server, Cpu, TerminalSquare, Loader2, AlertCircle } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { projectsApi, configsApi, deviceTypesApi } from '@/api/client';
import type { NodeModel, Nos, NodeKind } from '@/api/types';
import { useUiStore } from '@/store/uiStore';
import { useTopologyStore } from '@/store/topologyStore';
import { WorkspaceEmptyState } from '@/components/shell/WorkspaceEmptyState';
import { Select } from '@/components/ui/Select';
import { HScrollToolbar } from '@/components/shell/HScrollToolbar';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/lib/cn';
import { DeviceName } from '@/components/ui/DeviceName';
import { isEmulatedRouterNos } from '@/lib/emulNos';
import { nodeTypeLabel } from '@/components/icons/NetworkDeviceIcon';
import { clearOfOverlays, CollapseToggle, DockToggle, FloatingWindow, overlayElementsFor, useDock } from '@/components/ui/FloatingWindow';

type Tab = 'running' | 'diff' | 'export';

const NOS_LABEL: Record<Nos, string> = {
  forgeos: 'NetGeo OS',
  ios: 'Cisco IOS',
  iosxr: 'Cisco IOS-XR',
  nxos: 'Cisco NX-OS',
  junos: 'Juniper JunOS',
  eos: 'Arista EOS',
  routeros: 'MikroTik RouterOS',
  vyos: 'VyOS',
  sros: 'Nokia SR-OS',
  srl: 'Nokia SR Linux',
  frr: 'FRRouting',
  vrp: 'Huawei VRP',
  ovs: 'Open vSwitch',
  bird: 'BIRD',
};

// Target dialects for Export — mirrors ConsolePanel's render-vendor list.
const EXPORT_VENDORS = [
  { id: '', label: 'Native (per device)' },
  { id: 'ios', label: 'Cisco IOS' },
  { id: 'junos', label: 'Juniper JunOS' },
  { id: 'eos', label: 'Arista EOS' },
  { id: 'routeros', label: 'MikroTik RouterOS' },
  { id: 'vyos', label: 'VyOS' },
  { id: 'frr', label: 'FRRouting' },
  { id: 'sros', label: 'Nokia SR-OS' },
  { id: 'srl', label: 'Nokia SR Linux' },
  { id: 'vrp', label: 'Huawei VRP' },
];

function kindIcon(kind: NodeKind): LucideIcon {
  if (kind === 'switch') return Network;
  if (kind === 'server' || kind === 'host') return Server;
  if (kind === 'router' || kind === 'firewall') return Router;
  return Cpu;
}

export function ConfigWorkspace() {
  const projectId = useUiStore((s) => s.projectId);
  const setViewMode = useUiStore((s) => s.setViewMode);
  const setDrawerTab = useUiStore((s) => s.setDrawerTab);
  const selectNode = useTopologyStore((s) => s.select);
  const toast = useToast();
  const [tab, setTab] = useState<Tab>('running');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [vendor, setVendor] = useState('');
  const [copied, setCopied] = useState(false);
  const [applyState, setApplyState] = useState<{ key: string; version: number; status: 'applying' | 'applied' | 'failed'; error?: string } | null>(null);
  const devicesDock = useDock('config-devices', {
    mode: 'docked',
    rect: { x: window.innerWidth - 312, y: 76, w: 296, h: Math.max(240, Math.min(620, window.innerHeight - 164)) },
  });
  // A floating Devices window restored from storage must not cover the Export button row (RC18 F-08).
  useEffect(() => {
    if (devicesDock.mode === 'floating') devicesDock.setRect(clearOfOverlays(devicesDock.rect, overlayElementsFor('config-devices')));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const applying = useRef(false);
  const selectionKey = useRef('');
  const selectionVersion = useRef(0);

  const { data: project } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => projectsApi.get(projectId!),
    enabled: !!projectId,
  });

  const { data: topo, isLoading } = useQuery({
    queryKey: ['topology', projectId],
    queryFn: () => projectsApi.topology(projectId!),
    enabled: !!projectId,
    staleTime: 60_000,
  });

  const nodes = topo?.nodes ?? [];
  const selected = nodes.find((n) => n.id === selectedId) ?? nodes[0] ?? null;
  const nodeId = selected?.id ?? null;

  const runningQ = useQuery({
    queryKey: ['configs', nodeId],
    queryFn: () => configsApi.liveHistory(nodeId!),
    enabled: tab === 'running' && !!nodeId,
    staleTime: 30_000,
  });
  const diffQ = useQuery({
    queryKey: ['config-diff', nodeId],
    queryFn: () => configsApi.diff(nodeId!),
    enabled: tab === 'diff' && !!nodeId,
    staleTime: 30_000,
  });
  const exportQ = useQuery({
    queryKey: ['config-export', projectId, vendor],
    queryFn: () => configsApi.exportProject(projectId!, vendor || undefined),
    enabled: tab === 'export' && !!projectId,
    staleTime: 30_000,
  });
  // liveHistory always puts the freshly rendered artifact first; never prefer a stale stored config_ref.
  const artifact = runningQ.data?.[0];
  const applyKey = `${projectId ?? ''}:${nodeId ?? ''}:${artifact?.id ?? ''}`;
  if (selectionKey.current !== applyKey) {
    selectionKey.current = applyKey;
    selectionVersion.current += 1;
  }
  const currentApply = applyState?.key === applyKey && applyState.version === selectionVersion.current ? applyState : null;
  const pendingApply = applyState?.status === 'applying';
  const applyReason = project?.mode !== 'pure-emul' ? 'Requires a pure-emul project.'
    : selected?.mode !== 'emul' ? 'Select an emulated device.'
    : selected.vm ? 'A virtual machine is configured in its own console.'
    : !isEmulatedRouterNos(selected.nos) ? 'Select an FRR, BIRD, VyOS, SR Linux or Arista EOS device.'
    : !artifact ? 'Generate and store a config first.'
    : artifact.vendor.toLowerCase() !== selected.nos || artifact.format !== 'cli' ? `Requires a stored ${NOS_LABEL[selected.nos]} CLI config.`
    : null;

  const apply = async () => {
    if (applyReason || !projectId || !nodeId || !artifact || applying.current) return;
    applying.current = true;
    const key = applyKey;
    const version = selectionVersion.current;
    setApplyState({ key, version, status: 'applying' });
    try {
      await configsApi.apply(projectId, nodeId, artifact.id);
      if (selectionKey.current === key && selectionVersion.current === version) setApplyState({ key, version, status: 'applied' });
    } catch {
      // Backend/runtime failures may contain config text; never display server details.
      if (selectionKey.current === key && selectionVersion.current === version) setApplyState({ key, version, status: 'failed', error: 'Apply failed. Check the lab and backend logs, then retry.' });
    } finally {
      applying.current = false;
      if (selectionKey.current !== key || selectionVersion.current !== version) {
        setApplyState((state) => state?.key === key && state.version === version ? null : state);
      }
    }
  };

  if (!projectId) {
    return (
      <div className="absolute inset-0">
        <WorkspaceEmptyState
          icon={FileCode2}
          title="No project open"
          hint="Open a project from the Projects portal to inspect and export its device configs."
        />
      </div>
    );
  }

  const runningText = artifact?.content || '';
  const exportText = selected ? exportQ.data?.configs[selected.name] ?? '' : '';
  const copyText = tab === 'running' ? runningText : tab === 'diff' ? diffQ.data?.diff ?? '' : exportText;

  const copy = async () => {
    if (!copyText) return;
    try {
      await navigator.clipboard.writeText(copyText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
      toast.success('Copied');
    } catch {
      toast.error('Copy failed. Clipboard access was denied.');
    }
  };

  const exportConfigs = async () => {
    try {
      await configsApi.downloadProjectConfigs(projectId, vendor || undefined);
      toast.success('Vendor config download started');
    } catch {
      toast.error('Export failed. Try again.');
    }
  };

  const devicesBody = (
    <>
      <div data-dock-drag className="border-b border-fg/10 p-3">
        <div className="mb-2 flex items-center justify-between gap-2">
          <span className="text-xs font-semibold text-fg/85">Devices</span>
          <span className="mr-auto rounded-full bg-fg/8 px-2 py-0.5 text-[10px] text-fg/60">{nodes.length}</span>
          {devicesDock.mode === 'floating' && (
            <CollapseToggle collapsed={devicesDock.collapsed} onChange={devicesDock.setCollapsed} />
          )}
          <DockToggle mode={devicesDock.mode} onChange={devicesDock.setMode} edge="right" />
        </div>
      </div>
      <div className="ng-scroll flex-1 overflow-y-auto p-1.5" role="listbox" aria-label="Devices">
        {isLoading ? (
          <p className="p-3 text-xs text-fg/40">Loading devices…</p>
        ) : nodes.length === 0 ? (
          <p className="p-3 text-xs text-fg/60">This project has no devices yet.</p>
        ) : (
          nodes.map((n) => (
            <DeviceRow
              key={n.id}
              node={n}
              active={n.id === nodeId}
              onSelect={() => setSelectedId(n.id)}
            />
          ))
        )}
      </div>
    </>
  );

  return (
    <div className="absolute inset-0 flex gap-3 bg-surface p-3 pl-[116px] font-sans">
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-fg/15 bg-panel shadow-glass">
        {/* Toolbar + tabs */}
        <div data-topo-toolbar className="flex min-h-14 shrink-0 items-center gap-3 border-b border-fg/10 bg-panel px-3">
          <div className="flex shrink-0 gap-1 rounded-full border border-fg/10 bg-surface p-1 text-xs font-medium" role="tablist" aria-label="Config views">
            {(['running', 'diff', 'export'] as const).map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={cn(
                  'rounded-full px-3 py-1.5 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60',
                  tab === t
                    ? 'bg-fg/15 text-fg'
                    : 'text-fg/70 hover:bg-fg/10 hover:text-fg',
                )}
              >
                {t === 'running' ? 'Running config' : t === 'diff' ? 'Diff' : 'Export'}
              </button>
            ))}
          </div>

          {/* Select's own dropdown is `absolute` (ui/Select.tsx) -- kept
              outside HScrollToolbar below, same reasoning as TopBar's
              UpdatesButton/user-menu (an overflow-x-auto ancestor clips a
              popover vertically too, CSS2.1 11.1.1). Copy/Export never open
              a popover, so they're safe inside the scroll. */}
          {tab === 'export' && (
            <Select
              value={vendor}
              onChange={setVendor}
              aria-label="Export target vendor"
              options={EXPORT_VENDORS.map((v) => ({ value: v.id, label: v.label }))}
              className="w-48 shrink-0"
            />
          )}

          <HScrollToolbar className="flex-1 gap-3">
            {tab === 'running' && <>
              <button onClick={() => void apply()} disabled={!!applyReason || pendingApply}
                title={pendingApply && !currentApply ? 'Finish applying to the previous selection first.' : applyReason ?? 'Apply stored CLI config to the lab'}
                aria-describedby="config-apply-status"
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-fg/25 px-3 py-1.5 text-xs font-medium text-fg transition-colors hover:bg-fg/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60 disabled:cursor-not-allowed disabled:opacity-50">
                {pendingApply ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
                  : currentApply?.status === 'failed' ? <AlertCircle className="h-3.5 w-3.5" aria-hidden />
                  : <Check className="h-3.5 w-3.5" aria-hidden />}
                Apply to lab
              </button>
              <span id="config-apply-status" role="status" className="shrink-0 text-xs text-fg/65">
                {pendingApply ? currentApply ? 'Applying' : 'Applying to previous selection…' : applyReason ?? (currentApply?.status === 'applied' ? 'Applied' : currentApply?.status === 'failed' ? 'Failed' : 'Ready')}
              </span>
              {currentApply?.status === 'applied' && <button
                onClick={() => { selectNode({ nodeId }); setViewMode('topology'); setDrawerTab('console'); }}
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-fg/15 px-3 py-1.5 text-xs text-fg/80 hover:bg-fg/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60">
                <TerminalSquare className="h-3.5 w-3.5" aria-hidden />Open console
              </button>}
            </>}
            {tab === 'diff' && (
              <span className="shrink-0 rounded-full border border-fg/10 bg-surface px-3 py-1.5 text-xs text-fg/70">
                Compare: intent vs running
              </span>
            )}
          </HScrollToolbar>
          {/* Primary actions stay pinned: at narrow widths the scroll chevron used to cover them (RC12 UI-07). */}
          <div className="flex shrink-0 items-center gap-3">
  <button
    onClick={() => void copy()}
    disabled={!copyText}
    className="flex shrink-0 items-center gap-2 rounded-full border border-fg/10 px-3 py-1.5 text-xs font-medium text-fg/85 transition-colors hover:bg-fg/5 disabled:opacity-40"
  >
    {copied ? <Check className="h-4 w-4 text-success" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />}
    Copy
  </button>
  <button
    onClick={() => void exportConfigs()}
    className="flex shrink-0 items-center gap-2 rounded-full bg-accent px-3 py-1.5 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft"
  >
    <Download className="h-4 w-4" aria-hidden />
    Export vendor config
  </button>
          </div>
        </div>
        {tab === 'running' && currentApply?.error && <p role="alert" className="border-b border-fg/10 px-4 py-2 text-xs text-danger">{currentApply.error}</p>}

        {/* Body */}
        <div className="min-h-0 flex-1 bg-panel">
          {!selected ? (
            <WorkspaceEmptyState icon={FileCode2} title="Select a device" hint="Pick a device to view its config." />
          ) : tab === 'running' ? (
            <PaneState loading={runningQ.isLoading} error={runningQ.error} empty={!runningText}
              emptyMsg={`${selected.name} has no generated config yet — generate one from the topology's Config panel.`}>
              <CodePane text={runningText} />
            </PaneState>
          ) : tab === 'diff' ? (
            <PaneState loading={diffQ.isLoading} error={diffQ.error} empty={false}>
              {diffQ.data && !diffQ.data.changed ? (
                <div className="grid h-full place-items-center text-center text-fg/45">
                  <div className="space-y-2">
                    <Check className="mx-auto h-8 w-8 text-success" aria-hidden />
                    <p className="text-sm">
                      {diffQ.data.had_stored
                        ? 'Stored config is in sync with intent.'
                        : 'No stored config to compare — intent matches a fresh render.'}
                    </p>
                  </div>
                </div>
              ) : (
                <DiffPane node={selected} diff={diffQ.data?.diff ?? ''} />
              )}
            </PaneState>
          ) : (
            <PaneState loading={exportQ.isLoading} error={exportQ.error} empty={!exportText}
              emptyMsg={`No renderable config for ${selected.name} in this dialect (hosts and clouds have no device config).`}>
              <CodePane text={exportText} />
            </PaneState>
          )}
        </div>
      </main>

      {/* Device inspector lives on the right so the editor remains the visual
          anchor and the centered NavigationRail never obscures device names. */}
      {devicesDock.mode === 'floating' ? (
        <FloatingWindow
          label="Config devices"
          rect={devicesDock.rect}
          onRect={devicesDock.setRect}
          collapsed={devicesDock.collapsed}
          panel="config-devices"
        >
          {devicesBody}
        </FloatingWindow>
      ) : (
        <aside
          data-occupant
          data-docked="right"
          className="flex w-56 shrink-0 flex-col overflow-hidden glass-strong rounded-xl border border-fg/15 shadow-glass lg:w-[296px]"
        >
          {devicesBody}
        </aside>
      )}
    </div>
  );
}

function DeviceRow({ node, active, onSelect }: { node: NodeModel; active: boolean; onSelect: () => void }) {
  const Icon = kindIcon(node.kind);
  const { data: deviceTypes } = useQuery({ queryKey: ['device-types'], queryFn: () => deviceTypesApi.list(), staleTime: Infinity });
  const deviceType = deviceTypes?.find((dt) => dt.id === node.device_type_id);
  return (
    <button
      role="option"
      aria-selected={active}
      onClick={onSelect}
      className={cn(
        'relative flex w-full items-center gap-3 rounded-lg px-2.5 py-2.5 text-left transition-colors',
        active ? 'bg-fg/10' : 'hover:bg-fg/5',
      )}
    >
      {active && <span className="absolute inset-y-2 right-0 w-0.5 rounded-full bg-accent" aria-hidden />}
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-fg/10 bg-surface">
        <Icon className={cn('h-[18px] w-[18px]', active ? 'text-fg' : 'text-fg/55')} aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <DeviceName name={node.name} className={cn('text-xs font-medium', active ? 'text-fg' : 'text-fg/70')} />
        <span className="mt-0.5 block truncate text-[11px] text-fg/45">
          {NOS_LABEL[node.nos]}, {nodeTypeLabel(node, deviceType)}
        </span>
      </span>
    </button>
  );
}

/** Loading / error / empty gate shared by the three panes. */
function PaneState({
  loading,
  error,
  empty,
  emptyMsg,
  children,
}: {
  loading: boolean;
  error: unknown;
  empty: boolean;
  emptyMsg?: string;
  children: ReactNode;
}) {
  if (loading) return <p className="p-6 text-sm text-fg/40">Loading…</p>;
  if (error)
    return <p className="p-6 text-sm text-danger">{(error as Error)?.message ?? 'Failed to load.'}</p>;
  if (empty)
    return (
      <div className="grid h-full place-items-center p-6 text-center text-fg/40">
        <div className="space-y-2">
          <FileCode2 className="mx-auto h-8 w-8" aria-hidden />
          <p className="max-w-sm text-xs leading-relaxed">{emptyMsg}</p>
        </div>
      </div>
    );
  return <>{children}</>;
}

/** Line-numbered mono config view (JetBrains Mono via font-mono token). */
function CodePane({ text }: { text: string }) {
  const lines = text.replace(/\n$/, '').split('\n');
  return (
    <div className="ng-scroll h-full overflow-auto bg-panel p-4 font-mono text-[12.5px] leading-relaxed">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((line, i) => (
            <tr key={i}>
              <td className="w-10 select-none border-r border-fg/10 pr-3 text-right text-fg/30">{i + 1}</td>
              <td className="whitespace-pre-wrap pl-4 text-fg/85">{line || ' '}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Cell = { n: number | null; text: string; kind: 'ctx' | 'add' | 'del' | 'gap' };

/** Reconstruct a side-by-side split from a unified diff string.
 *  Left = regenerated-from-intent (`+`), Right = stored/running (`-`). */
function splitUnified(diff: string): { left: Cell; right: Cell }[] {
  const rows: { left: Cell; right: Cell }[] = [];
  let leftNo = 1;
  let rightNo = 1;
  let dels: string[] = [];
  let adds: string[] = [];
  const gap: Cell = { n: null, text: '', kind: 'gap' };

  const flush = () => {
    const m = Math.max(dels.length, adds.length);
    for (let k = 0; k < m; k++) {
      const left: Cell = k < adds.length ? { n: leftNo++, text: adds[k]!, kind: 'add' } : gap;
      const right: Cell = k < dels.length ? { n: rightNo++, text: dels[k]!, kind: 'del' } : gap;
      rows.push({ left, right });
    }
    dels = [];
    adds = [];
  };

  for (const raw of diff.split('\n')) {
    if (raw.startsWith('+++') || raw.startsWith('---')) continue;
    if (raw.startsWith('@@')) {
      flush();
      const m = /@@ -(\d+),?\d* \+(\d+)/.exec(raw);
      if (m) {
        rightNo = Number(m[1]);
        leftNo = Number(m[2]);
      }
      continue;
    }
    if (raw.startsWith('-')) dels.push(raw.slice(1));
    else if (raw.startsWith('+')) adds.push(raw.slice(1));
    else {
      // Context line (may be prefixed by a single space, or a trailing empty line).
      flush();
      const text = raw.startsWith(' ') ? raw.slice(1) : raw;
      rows.push({
        left: { n: leftNo++, text, kind: 'ctx' },
        right: { n: rightNo++, text, kind: 'ctx' },
      });
    }
  }
  flush();
  return rows;
}

function DiffPane({ node, diff }: { node: NodeModel; diff: string }) {
  const rows = useMemo(() => splitUnified(diff), [diff]);
  return (
    <div className="flex h-full">
      <DiffColumn title="Intent Config" rows={rows} side="left" />
      <div className="w-px shrink-0 bg-fg/10" aria-hidden />
      <DiffColumn title={`Running Config (${node.name})`} rows={rows} side="right" />
    </div>
  );
}

function DiffColumn({
  title,
  rows,
  side,
}: {
  title: string;
  rows: { left: Cell; right: Cell }[];
  side: 'left' | 'right';
}) {
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-fg/10 bg-panel px-4 py-2 font-mono text-[12px] text-fg/60">
        {title}
      </div>
      <div className="ng-scroll flex-1 overflow-auto bg-panel p-4 font-mono text-[12.5px] leading-relaxed">
        <table className="w-full border-collapse">
          <tbody>
            {rows.map((r, i) => {
              const cell = side === 'left' ? r.left : r.right;
              return (
                <tr key={i}>
                  <td className="w-10 select-none border-r border-fg/10 pr-3 text-right text-fg/30">
                    {cell.n ?? ''}
                  </td>
                  <td
                    className={cn(
                      'whitespace-pre-wrap pl-4',
                      cell.kind === 'add' && 'bg-success/10 text-success',
                      cell.kind === 'del' && 'bg-danger/10 text-danger',
                      cell.kind === 'ctx' && 'text-fg/70',
                      cell.kind === 'gap' && 'select-none bg-fg/5',
                    )}
                  >
                    {cell.kind === 'add' && <span className="mr-2 opacity-50">+</span>}
                    {cell.kind === 'del' && <span className="mr-2 opacity-50">-</span>}
                    {cell.kind === 'gap' ? ' ' : cell.text || ' '}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
