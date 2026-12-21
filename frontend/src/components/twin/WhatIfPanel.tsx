/**
 * WhatIfPanel — saved what-if scenarios (NG-TW-05), bottom-left of the twin.
 * A scenario is a named set of link/node up-down changes plus src→dst probes; Run
 * settles the current twin with and without the changes (isolated, nothing is
 * stored) and shows each probe's verdict: unchanged / broken / restored / rerouted.
 */
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronUp, FlaskConical, Loader2, Play, Plus, Trash2, X } from 'lucide-react';
import { twinApi, type ApiError } from '@/api/client';
import type { LinkModel, NodeModel, WhatIfMutation, WhatIfProbe, WhatIfRun } from '@/api/types';
import { useUiStore } from '@/store/uiStore';
import { Select } from '@/components/ui/Select';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

const KINDS: { value: WhatIfMutation['kind']; label: string }[] = [
  { value: 'link_down', label: 'Link down' },
  { value: 'link_up', label: 'Link up' },
  { value: 'node_down', label: 'Node down' },
  { value: 'node_up', label: 'Node up' },
];

const VERDICT_TONE: Record<string, string> = {
  broken: 'bg-danger/15 text-danger',
  restored: 'bg-success/15 text-success',
  rerouted: 'bg-warning/15 text-warning',
  unchanged: 'bg-fg/10 text-fg/60',
};

export function WhatIfPanel({ nodes, links }: { nodes: NodeModel[]; links: LinkModel[] }) {
  const projectId = useUiStore((s) => s.projectId);
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [runs, setRuns] = useState<Record<string, WhatIfRun>>({});

  const nodeName = useMemo(() => new Map(nodes.map((n) => [n.id, n.name])), [nodes]);
  const linkLabel = useMemo(() => {
    const owner = new Map(nodes.flatMap((n) => n.interfaces.map((i) => [i.id, n.name] as const)));
    return new Map(links.map((l) => [l.id, `${owner.get(l.a_iface) ?? '?'} ↔ ${owner.get(l.b_iface) ?? '?'}`]));
  }, [nodes, links]);

  const key = ['whatif', projectId];
  const list = useQuery({ queryKey: key, queryFn: () => twinApi.listWhatIf(projectId!), enabled: !!projectId && open });
  const run = useMutation({
    mutationFn: (id: string) => twinApi.runWhatIf(projectId!, id),
    onSuccess: (r) => setRuns((prev) => ({ ...prev, [r.scenario_id]: r })),
  });
  const remove = useMutation({
    mutationFn: (id: string) => twinApi.deleteWhatIf(projectId!, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const err = (run.error ?? remove.error) as ApiError | null;

  return (
    // left-28 clears the navigation rail (left-6 + 76 px); data-occupant moves the minimap out of the way.
    <div className={cn('pointer-events-none absolute bottom-20 left-28 w-[272px] max-w-[calc(100vw-8rem)] max-[1080px]:w-[236px]', zc.workspace)}>
      <div data-occupant className="glass pointer-events-auto rounded-lg border border-fg/10 shadow-glass">
        <button
          onClick={() => setOpen((o) => !o)}
          className="flex w-full items-center justify-between gap-2 px-3 py-2"
          aria-expanded={open}
        >
          <span className="flex items-center gap-1.5 text-xs font-semibold text-fg/80">
            <FlaskConical className="h-4 w-4 text-fg/60" />
            What-if scenarios
            {!!list.data?.length && (
              <span className="rounded-full bg-fg/10 px-1.5 py-0.5 text-[10px] text-fg/60">{list.data.length}</span>
            )}
          </span>
          {open ? <ChevronDown className="h-4 w-4 text-fg/40" /> : <ChevronUp className="h-4 w-4 text-fg/40" />}
        </button>

        {open && (
          <div className="max-h-[420px] space-y-2 overflow-y-auto border-t border-fg/10 p-2 ng-scroll">
            {list.isLoading && <Loader2 className="mx-auto h-4 w-4 animate-spin text-fg/40" />}
            {list.data?.length === 0 && !drafting && (
              <p className="px-1 py-1 text-[11px] text-fg/45">
                Save a set of failures (link or node down) and the paths to check, then re-run it any time
                against the current twin.
              </p>
            )}
            {list.data?.map((s) => {
              const r = runs[s.id];
              return (
                <div key={s.id} className="rounded-md bg-fg/5 px-2 py-1.5">
                  <div className="flex items-center gap-1">
                    <span className="min-w-0 flex-1 truncate text-[12px] font-medium text-fg/85" title={s.name}>
                      {s.name}
                    </span>
                    <button
                      onClick={() => run.mutate(s.id)}
                      disabled={run.isPending}
                      aria-label={`Run ${s.name}`}
                      className="grid h-6 w-6 place-items-center rounded text-fg/60 hover:bg-fg/10 hover:text-fg disabled:opacity-40"
                    >
                      {run.isPending && run.variables === s.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                    </button>
                    <button
                      onClick={() => remove.mutate(s.id)}
                      aria-label={`Delete ${s.name}`}
                      className="grid h-6 w-6 place-items-center rounded text-fg/40 hover:bg-fg/10 hover:text-danger"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <p className="text-[10px] text-fg/45">
                    {s.mutations
                      .map((m) => `${m.kind.replace('_', ' ')} ${(m.kind.startsWith('link') ? linkLabel : nodeName).get(m.target_id) ?? m.target_id}`)
                      .join(', ') || 'no changes'}
                  </p>
                  {r && (
                    <ul className="mt-1 space-y-0.5">
                      {r.results.map((p, i) => (
                        <li key={i} className="flex items-center gap-1.5 text-[11px] text-fg/70">
                          <span className="min-w-0 flex-1 truncate">
                            {nodeName.get(p.src) ?? p.src} → {nodeName.get(p.dst) ?? p.dst}
                          </span>
                          <span
                            className={cn('rounded-full px-1.5 py-0.5 text-[10px] font-medium', VERDICT_TONE[p.verdict])}
                            title={`before: ${p.path_before.join(' › ') || 'no path'}\nafter: ${p.path_after.join(' › ') || 'no path'}`}
                          >
                            {p.verdict}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
            {err && <p className="px-1 text-[11px] text-danger">{err.message || 'Request failed'}</p>}
            {drafting ? (
              <Draft
                nodes={nodes}
                links={links}
                linkLabel={linkLabel}
                onDone={() => {
                  setDrafting(false);
                  void qc.invalidateQueries({ queryKey: key });
                }}
              />
            ) : (
              <button
                onClick={() => setDrafting(true)}
                disabled={nodes.length < 2}
                className="flex w-full items-center justify-center gap-1 rounded-md border border-dashed border-fg/20 py-1.5 text-[11px] text-fg/60 hover:border-fg/40 hover:text-fg disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" /> New scenario
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function Draft({
  nodes,
  links,
  linkLabel,
  onDone,
}: {
  nodes: NodeModel[];
  links: LinkModel[];
  linkLabel: Map<string, string>;
  onDone: () => void;
}) {
  const projectId = useUiStore((s) => s.projectId);
  const [name, setName] = useState('');
  const [mutations, setMutations] = useState<WhatIfMutation[]>([]);
  const [probes, setProbes] = useState<WhatIfProbe[]>([]);
  const [kind, setKind] = useState<WhatIfMutation['kind']>('link_down');
  const [target, setTarget] = useState('');
  const [src, setSrc] = useState('');
  const [dst, setDst] = useState('');
  const save = useMutation({
    mutationFn: () => twinApi.createWhatIf(projectId!, { name: name.trim(), mutations, probes }),
    onSuccess: onDone,
  });

  const nodeOpts = nodes.map((n) => ({ value: n.id, label: n.name }));
  const targetOpts = kind.startsWith('link')
    ? links.map((l) => ({ value: l.id, label: linkLabel.get(l.id) ?? l.id }))
    : nodeOpts;
  const label = (id: string) => nodes.find((n) => n.id === id)?.name ?? linkLabel.get(id) ?? id;
  const err = save.error as ApiError | null;

  return (
    <div className="space-y-2 rounded-md border border-fg/10 p-2">
      <input
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="Scenario name, e.g. Core link fails"
        aria-label="Scenario name"
        className="w-full rounded-md border border-fg/10 bg-fg/5 px-2 py-1 text-xs text-fg/85 outline-none placeholder:text-fg/30 focus:border-fg/40"
      />

      <div className="flex items-center gap-1">
        <Select value={kind} onChange={(v) => { setKind(v as WhatIfMutation['kind']); setTarget(''); }} options={KINDS} aria-label="Change" className="w-[96px]" menuPosition="top" />
        <Select value={target} onChange={setTarget} options={targetOpts} placeholder="target…" aria-label="Target" className="min-w-0 flex-1" menuPosition="top" />
        <AddButton label="Add change" disabled={!target} onClick={() => { setMutations((m) => [...m, { kind, target_id: target }]); setTarget(''); }} />
      </div>
      <Chips items={mutations.map((m) => `${m.kind.replace('_', ' ')} ${label(m.target_id)}`)} onRemove={(i) => setMutations((m) => m.filter((_, j) => j !== i))} />

      <div className="flex items-center gap-1">
        <Select value={src} onChange={setSrc} options={nodeOpts} placeholder="from…" aria-label="Probe source" className="min-w-0 flex-1" menuPosition="top" />
        <span className="text-[11px] text-fg/40">→</span>
        <Select value={dst} onChange={setDst} options={nodeOpts} placeholder="to…" aria-label="Probe destination" className="min-w-0 flex-1" menuPosition="top" />
        <AddButton label="Add probe" disabled={!src || !dst || src === dst} onClick={() => { setProbes((p) => [...p, { src, dst }]); setSrc(''); setDst(''); }} />
      </div>
      <Chips items={probes.map((p) => `${label(p.src)} → ${label(p.dst)}`)} onRemove={(i) => setProbes((p) => p.filter((_, j) => j !== i))} />

      {err && <p className="text-[11px] text-danger">{err.message || 'Could not save'}</p>}
      <div className="flex gap-1">
        <button
          onClick={() => save.mutate()}
          disabled={!name.trim() || probes.length === 0 || save.isPending}
          className="flex-1 rounded-md bg-accent px-2 py-1.5 text-xs font-semibold text-accent-fg hover:bg-accent-soft disabled:opacity-40"
        >
          {save.isPending ? 'Saving…' : 'Save scenario'}
        </button>
        <button onClick={onDone} className="rounded-md px-2 py-1.5 text-xs text-fg/60 hover:bg-fg/10">
          Cancel
        </button>
      </div>
    </div>
  );
}

function AddButton({ label, disabled, onClick }: { label: string; disabled: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-fg/10 text-fg/70 hover:bg-fg/15 disabled:opacity-30"
    >
      <Plus className="h-3.5 w-3.5" />
    </button>
  );
}

function Chips({ items, onRemove }: { items: string[]; onRemove: (i: number) => void }) {
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {items.map((t, i) => (
        <span key={i} className="flex items-center gap-1 rounded-full bg-fg/10 px-2 py-0.5 text-[10px] text-fg/75">
          {t}
          <button onClick={() => onRemove(i)} aria-label={`Remove ${t}`} className="text-fg/40 hover:text-fg">
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
    </div>
  );
}
