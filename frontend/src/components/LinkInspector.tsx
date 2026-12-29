/**
 * LinkInspector — the Inspector for a selected cable (RC23 T-04): cable type (only media both
 * ports take, same rule as the port picker), admin state, bandwidth, delay, loss and MTU.
 * Edits are optimistic, undoable, and PATCH the existing link/cable endpoints.
 */
import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { linksApi, physicalApi, projectsApi } from '@/api/client';
import type { CableMedia, LinkModel, Topology } from '@/api/types';
import { Select } from '@/components/ui/Select';
import { isComboTwin, portCompatibility, sharedMedia } from '@/lib/cablePorts';
import { applyRePort, planRePort, rePortErrorMessage, type RePortPlan } from '@/lib/cableSync';
import { recordEdit } from '@/store/historyStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useTopoUiStore } from '@/store/topoUiStore';
import { useUiStore } from '@/store/uiStore';

const MEDIA_LABEL: Record<string, string> = {
  cat5e: 'Cat5e copper', cat6: 'Cat6 copper', cat6a: 'Cat6A copper', mmf_om3: 'Fiber OM3', mmf_om4: 'Fiber OM4',
  smf_os2: 'Fiber OS2', dac: 'DAC', aoc: 'AOC', coax: 'Coax', gpon_drop: 'PON drop', serial: 'Serial',
};

type LinkPatch = Partial<Pick<LinkModel, 'bandwidth' | 'delay' | 'loss' | 'mtu' | 'status'>>;

function NumberField({ label, value, unit, min, max, step, onCommit }: {
  label: string; value: number; unit: string; min: number; max: number; step?: number; onCommit: (v: number) => void;
}) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const v = Number(text);
    if (text.trim() === '' || !Number.isFinite(v) || v < min || v > max) return setText(String(value));
    if (v !== value) onCommit(v);
  };
  return (
    <label className="contents">
      <span className="self-center text-fg/60">{label}</span>
      <span className="flex items-center gap-1.5">
        <input
          type="number"
          inputMode="decimal"
          min={min}
          max={max}
          step={step ?? 1}
          value={text}
          aria-label={label}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget as HTMLInputElement).blur()}
          className="h-7 w-full min-w-0 rounded-md border border-fg/15 bg-fg/5 px-2 text-xs text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
        />
        <span className="w-10 shrink-0 text-fg/60">{unit}</span>
      </span>
    </label>
  );
}

export function LinkInspector({ link }: { link: LinkModel }) {
  const nodesById = useTopologyStore((s) => s.nodes);
  const upsertLink = useTopologyStore((s) => s.upsertLink);
  const simState = useUiStore((s) => s.simState);
  const deleteSelected = useTopoUiStore((s) => s.deleteSelected);
  const queryClient = useQueryClient();
  const topologyQ = useQuery({ queryKey: ['topology', link.project_id], queryFn: () => projectsApi.topology(link.project_id) });
  const cable = topologyQ.data?.cables?.find((c) => c.link_id === link.id);
  const [error, setError] = useState<string | null>(null);

  const end = (ifaceId: string) => {
    for (const n of nodesById.values()) {
      const i = n.interfaces.find((x) => x.id === ifaceId);
      if (i) return { label: `${n.name} ${i.name}`, iface: i, node: n };
    }
    return { label: ifaceId, iface: null, node: null };
  };
  const a = end(link.a_iface), b = end(link.b_iface);
  const media = a.iface && b.iface ? sharedMedia(a.iface, b.iface).filter((m): m is CableMedia => m !== 'wireless' && m !== 'auto') : [];

  // A step that fails throws, so undo/redo reports it instead of counting it as done; only an edit made here writes in the panel.
  const refused = (text: string) => (e: { message?: string }) => setError(e?.message ? `${text} (${e.message})` : text);
  const sendLink = (p: LinkPatch) => {
    const current = useTopologyStore.getState().links.get(link.id) ?? link;
    upsertLink({ ...current, ...p });
    setError(null);
    return linksApi.update(link.id, p).then((l) => upsertLink(l), (e) => { upsertLink(current); throw e; });
  };
  const patchLink = (p: LinkPatch) => {
    const before = Object.fromEntries(Object.keys(p).map((k) => [k, link[k as keyof LinkPatch]])) as LinkPatch;
    void sendLink(p).then(() => recordEdit(link.project_id, { label: 'Edit link', key: `link:${link.id}:${Object.keys(p).sort().join(',')}`, undo: () => sendLink(before), redo: () => sendLink(p) }), refused('Failed to save this change. The link keeps its old value.'));
  };

  const setCache = (next: NonNullable<typeof cable>) => queryClient.setQueryData<Topology>(['topology', link.project_id], (t) => t
    ? { ...t, cables: [...(t.cables ?? []).filter((c) => c.link_id !== link.id), next] }
    : t);
  const sendMedia = (m: CableMedia) => {
    setError(null);
    const current = queryClient.getQueryData<Topology>(['topology', link.project_id])?.cables?.find((c) => c.link_id === link.id);
    const req = current
      ? physicalApi.updateCable(current.id, { media: m })
      : physicalApi.createCable({ project_id: link.project_id, link_id: link.id, media: m, length_m: 1, label: 'estimate' });
    return req.then((c) => void setCache(c));
  };
  const changeMedia = (m: string) => {
    const before = cable?.media;
    if (m === before) return;
    void sendMedia(m as CableMedia).then(() => {
      if (before) recordEdit(link.project_id, { label: 'Change cable type', undo: () => sendMedia(before), redo: () => sendMedia(m as CableMedia) });
    }, refused('Failed to change the cable type.'));
  };

  /** Ports of this end's device the cable can go to: its own, and every free one that takes this cable. */
  const portsFor = (own: ReturnType<typeof end>, far: ReturnType<typeof end>) => (own.node?.interfaces ?? []).filter((p) => p.id === own.iface?.id
    || (p.peer_link_id == null && !isComboTwin(p, own.node!.interfaces) && !!far.iface && portCompatibility(far.iface, p, cable?.media ?? 'auto').ok));
  const sendMove = (plan: RePortPlan, direction: 'after' | 'before') => {
    setError(null);
    return applyRePort(plan, direction).then((done) => {
      upsertLink(done.link);
      void queryClient.invalidateQueries({ queryKey: ['topology', plan.projectId] });
      void queryClient.invalidateQueries({ queryKey: ['plant', plan.projectId] });
    });
  };
  const movePort = (which: 'a' | 'b', portId: string) => {
    const own = which === 'a' ? a : b, far = which === 'a' ? b : a, target = own.node?.interfaces.find((p) => p.id === portId);
    if (!own.iface || !far.iface || !target || target.id === own.iface.id) return;
    const plan = planRePort(link, which, far.iface, target, cable ?? null, cable?.length_m ?? 1, false, own.iface);
    void sendMove(plan, 'after').then(() => recordEdit(link.project_id, { label: 'Move cable', undo: () => sendMove(plan, 'before'), redo: () => sendMove(plan, 'after') }), (e) => setError(rePortErrorMessage(e)));
  };

  const adminDown = link.status === 'admin_down';
  // A stopped sim carries no live state: "up" there was a lie (RC7 M19). A shut or failed link stays down.
  const state = adminDown ? 'shut down' : link.status === 'down' ? 'down' : simState === 'running' ? link.status ?? 'unknown' : 'idle (simulation stopped)';

  return (
    <div className="space-y-4 p-4">
      <p className="text-sm font-medium">Link</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-xs">
        <dt className="text-fg/60">From</dt><dd className="break-words text-fg/90">{a.label}</dd>
        <dt className="text-fg/60">To</dt><dd className="break-words text-fg/90">{b.label}</dd>
        <dt className="text-fg/60">State</dt><dd className="text-fg/90">{state}</dd>
      </dl>

      <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2 text-xs">
        {(['a', 'b'] as const).map((which) => {
          const own = which === 'a' ? a : b, far = which === 'a' ? b : a;
          return own.iface && link.type !== 'wireless' && (
            <label key={which} className="contents">
              <span className="max-w-28 self-center truncate text-fg/60" title={own.node?.name}>Port on {own.node?.name}</span>
              <Select
                aria-label={`Port on ${own.node?.name}`}
                value={own.iface.id}
                onChange={(id) => movePort(which, id)}
                options={portsFor(own, far).map((p) => ({ value: p.id, label: p.name }))}
                className="w-full"
              />
            </label>
          );
        })}
        <span className="self-center text-fg/60">Cable type</span>
        {media.length > 0 ? (
          <Select
            aria-label="Cable type"
            value={cable?.media ?? ''}
            placeholder="Not yet planned"
            onChange={changeMedia}
            options={media.map((m) => ({ value: m, label: MEDIA_LABEL[m] ?? m }))}
            className="w-full"
          />
        ) : (
          <span className="text-fg/90">{link.type === 'wireless' ? 'Wireless' : cable ? MEDIA_LABEL[cable.media] ?? cable.media : link.type}</span>
        )}
        <span className="self-center text-fg/60">Admin state</span>
        <span className="flex gap-1" role="group" aria-label="Admin state">
          {(['up', 'admin_down'] as const).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={(s === 'admin_down') === adminDown}
              onClick={() => (s === 'admin_down') !== adminDown && patchLink({ status: s })}
              className="h-7 flex-1 rounded-md border border-fg/15 px-2 text-xs text-fg/80 transition-colors hover:bg-fg/10 aria-pressed:border-fg/40 aria-pressed:bg-fg/15 aria-pressed:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
            >
              {s === 'up' ? 'Up' : 'Shut down'}
            </button>
          ))}
        </span>
        <NumberField label="Bandwidth" unit="Mbps" value={link.bandwidth} min={1} max={800000} onCommit={(v) => patchLink({ bandwidth: Math.round(v) })} />
        <NumberField label="Delay" unit="ms" value={+link.delay.toFixed(3)} min={0} max={10000} step={0.1} onCommit={(v) => patchLink({ delay: v })} />
        {/* The engine takes loss as a 0..1 drop probability; people think in percent. */}
        <NumberField label="Loss" unit="%" value={+(link.loss * 100).toFixed(3)} min={0} max={100} step={0.1} onCommit={(v) => patchLink({ loss: v / 100 })} />
        <NumberField label="MTU" unit="bytes" value={link.mtu} min={68} max={65535} onCommit={(v) => patchLink({ mtu: Math.round(v) })} />
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      <button
        type="button"
        onClick={() => deleteSelected?.()}
        className="flex min-h-9 items-center gap-1.5 rounded-lg border border-danger/30 px-3 text-xs text-danger/90 transition-colors hover:bg-danger/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
      >
        <Trash2 className="size-3.5" aria-hidden /> Delete link
      </button>
    </div>
  );
}
