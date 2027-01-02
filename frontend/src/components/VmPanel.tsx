/**
 * VmPanel — properties section of an emulated node that runs a real NOS from the user's own image
 * (QEMU or Dynamips): image, RAM/CPU against the computer's limits, ports, start/stop, saved disk.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { HardDrive, Play, RotateCw, Search, Square, Trash2 } from 'lucide-react';
import { emulationImagesApi, vmApi, type ApiError, type VirtualBoxMachine, type VmHost, type VmKind } from '@/api/client';
import type { NodeModel, VmConfig } from '@/api/types';
import { useVm } from '@/hooks/useVm';
import { useUiStore } from '@/store/uiStore';
import { Select } from '@/components/ui/Select';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';

const inputCls =
  'w-full rounded-md border border-fg/15 bg-recess/20 px-2 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50 disabled:opacity-50';
const btnCls =
  'flex flex-1 items-center justify-center gap-1.5 rounded-md border border-fg/15 bg-fg/5 px-2 py-1.5 text-xs text-fg/80 transition-colors hover:border-fg/40 hover:text-fg disabled:opacity-40';

/** Why this computer cannot run `kind`, in plain words, or null. */
export function vmProblem(host: VmHost, kind?: VmKind): string | null {
  if (kind?.engine === 'virtualbox') return host.virtualbox ? host.virtualbox.reason : 'VirtualBox cannot be used here.';
  if (!host.enabled) return host.reason;
  if (!kind) return null;
  if (kind.engine === 'dynamips') {
    if (!host.dynamips) return 'Dynamips is not installed on this computer.';
    if (!host.sandbox) return 'Dynamips needs bubblewrap (bwrap) to isolate the image. Install it first.';
    return null;
  }
  if (!host.qemu) return 'QEMU is not installed on this computer (qemu-system-x86_64 and qemu-img).';
  if (host.kvm === 'missing') return 'KVM is not available: virtualisation is off in the BIOS, or this computer has none.';
  if (host.kvm === 'denied') return "This user may not use KVM. Add the user to the 'kvm' group, then log in again.";
  return null;
}

export function defaultVm(kind: VmKind, image: string | null): VmConfig {
  return {
    kind: kind.key, image, ram_mb: kind.ram_mb, vcpus: kind.vcpus, nic_model: kind.nic_model, nics: kind.nics,
    disk_bus: kind.disk_bus, chassis: kind.default_chassis ?? null, slots: [], wics: [], idle_pc: null,
  };
}

/** The settings of a device that is a VirtualBox machine: everything but its ports stays in VirtualBox. */
export function virtualBoxVm(kind: VmKind, m: VirtualBoxMachine): VmConfig {
  return { ...defaultVm(kind, m.uuid), ram_mb: Math.max(32, m.ram_mb), vcpus: m.cpus, nics: m.adapters };
}

function Num({ label, value, min, max, disabled, onCommit }: {
  label: string; value: number; min: number; max: number; disabled: boolean; onCommit: (v: number) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  const commit = () => {
    const n = Math.round(Number(text));
    if (text !== null && text.trim() !== '' && Number.isFinite(n) && n !== value) onCommit(Math.min(max, Math.max(min, n)));
    setText(null);
  };
  return (
    <label className="block space-y-1">
      <span className="text-[11px] font-medium text-fg/40">{label}</span>
      <input
        type="number" className={inputCls} value={text ?? value} min={min} max={max} disabled={disabled}
        onChange={(e) => setText(e.target.value)} onBlur={commit}
        onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
      />
    </label>
  );
}

function Pick({ label, value, options, disabled, onChange }: {
  label: string; value: string; options: { value: string; label: string }[]; disabled: boolean; onChange: (v: string) => void;
}) {
  return (
    <label className="block space-y-1">
      <span className="text-[11px] font-medium text-fg/40">{label}</span>
      <Select aria-label={label} value={value} options={options} disabled={disabled} onChange={onChange} className="w-full" />
    </label>
  );
}

const same = (v: string) => ({ value: v, label: v });

export function VmPanel({ node, patch }: { node: NodeModel; patch: (p: Partial<NodeModel>) => void }) {
  const queryClient = useQueryClient();
  const openSettings = useUiStore((s) => s.openSettings);
  const hostQ = useQuery({ queryKey: ['vm-host'], queryFn: vmApi.host, refetchInterval: 15_000 });
  const imagesQ = useQuery({ queryKey: ['emulation-images'], queryFn: emulationImagesApi.list });
  const vm = node.vm ?? null;
  const vboxUsable = hostQ.data?.virtualbox?.reason === null;
  const vboxQ = useQuery({ queryKey: ['virtualbox'], queryFn: vmApi.virtualbox, enabled: vboxUsable, staleTime: 15_000 });
  const { status, act, busy, error, setError } = useVm(node.id, !!vm);
  const [confirmErase, setConfirmErase] = useState(false);
  const [idle, setIdle] = useState<{ value: string; count: number; applied?: boolean }[] | null>(null);
  const [searching, setSearching] = useState(false);

  const host = hostQ.data;
  if (!host) return null;
  if (!host.enabled && !vm && !vboxUsable) {
    return <p className="rounded-md bg-fg/5 px-2.5 py-2 text-[11px] leading-snug text-fg/50">{host.reason}</p>;
  }

  const kinds = new Map(host.kinds.map((k) => [k.key, k]));
  const kind = vm ? kinds.get(vm.kind) : undefined;
  const isVbox = kind?.engine === 'virtualbox';
  const machines = vboxQ.data?.machines ?? [];
  const machine = isVbox ? machines.find((m) => m.uuid === vm?.image) : undefined;
  const images = (imagesQ.data ?? []).filter((i) => kinds.has(i.kind));
  const running = status?.state === 'running';
  const locked = running || busy;
  const problem = vmProblem(host, kind);
  const set = (p: Partial<VmConfig>) => vm && patch({ vm: { ...vm, ...p } });
  const limits = host.limits;
  const usage = host.usage;
  const total = (usage?.ram_mb ?? 0) + (vm && !running ? vm.ram_mb : 0);
  const chassis = kind?.chassis?.find((c) => c.name === vm?.chassis);
  const image = isVbox ? machine : images.find((i) => i.id === vm?.image);

  const choose = (id: string) => {
    if (id === 'add') return openSettings('nos');
    if (id === '') return patch({ vm: null });
    const picked = machines.find((m) => m.uuid === id);
    const vboxKind = kinds.get('virtualbox');
    if (picked && vboxKind) return patch({ vm: virtualBoxVm(vboxKind, picked) });
    const row = images.find((i) => i.id === id);
    const k = row && kinds.get(row.kind);
    if (k) patch({ vm: vm?.kind === k.key ? { ...vm, image: id } : defaultVm(k, id) });
  };

  const findIdle = async () => {
    setSearching(true);
    setError(null);
    try {
      setIdle(await vmApi.idlePc(node.id));
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setSearching(false);
    }
  };

  return (
    <section className="space-y-2 rounded-md border border-fg/25 bg-fg/5 p-2.5" aria-label="Virtual machine">
      <h4 className="flex items-center gap-1.5 text-[11px] font-medium text-fg/60">
        <HardDrive className="h-3.5 w-3.5" /> Virtual machine
        {vm && (
          <span className={`ml-auto ${running ? 'text-success' : status?.state === 'failed' ? 'text-danger' : 'text-fg/45'}`}>
            {running ? `running${status?.rss_mb ? `, ${status.rss_mb} MB in use` : ''}` : status?.state ?? ''}
          </span>
        )}
      </h4>

      <Pick
        label="Image" value={vm?.image && image ? vm.image : vm ? 'gone' : ''} disabled={locked}
        onChange={(v) => v !== 'gone' && choose(v)}
        options={[
          { value: '', label: 'None (container)' },
          ...(vm && !image ? [{ value: 'gone', label: 'Choose an image…' }] : []),
          ...images.map((i) => ({
            value: i.id, label: `${i.image_ref} (${kinds.get(i.kind)?.label ?? i.kind})${i.eula_ack ? '' : ', licence not accepted'}`,
          })),
          ...machines.map((m) => ({ value: m.uuid, label: `${m.name} (VirtualBox)` })),
          ...(host.enabled ? [{ value: 'add', label: 'Add image…' }] : []),
        ]}
      />

      {vm && kind && (
        <>
          {problem && <p role="alert" className="text-xs text-warning">{problem}</p>}
          {!image && !isVbox && <p className="text-xs text-warning">This device has no image. Choose one of your images, or add one.</p>}
          {!image && isVbox && !problem && !vboxQ.isLoading && <p className="text-xs text-warning">{vboxQ.data?.reason ?? 'This machine is not in your VirtualBox.'}</p>}
          {isVbox && !host.enabled && (
            <p className="text-[11px] leading-snug text-fg/50">
              On this engine it can be cabled to other VirtualBox machines. To reach Cisco, MikroTik or container devices, run the engine in Linux: Settings, Runtime.
            </p>
          )}
          {kind.note && <p className="text-[11px] leading-snug text-fg/50">{kind.note}</p>}
          {isVbox ? (machine && (
            <p className="text-[11px] text-fg/50">{machine.ram_mb} MB RAM, {machine.cpus} CPU, {machine.adapters} network adapter{machine.adapters === 1 ? '' : 's'}. Adapters with a cable here are connected by NetGeo while it runs, then given back.</p>
          )) : <div className="grid grid-cols-2 gap-2">
            <Num label="RAM (MB)" value={vm.ram_mb} min={32} max={131072} disabled={locked} onCommit={(v) => set({ ram_mb: v })} />
            {kind.engine === 'qemu' ? (
              <>
                <Num label="CPUs" value={vm.vcpus} min={1} max={64} disabled={locked} onCommit={(v) => set({ vcpus: v })} />
                <Num label="Network ports" value={vm.nics} min={0} max={16} disabled={locked} onCommit={(v) => set({ nics: v })} />
                <Pick
                  label="Port model" value={vm.nic_model} disabled={locked}
                  options={['virtio-net-pci', 'e1000', 'vmxnet3', 'rtl8139'].map(same)}
                  onChange={(v) => set({ nic_model: v as VmConfig['nic_model'] })}
                />
                <Pick
                  label="Disk bus" value={vm.disk_bus} disabled={locked} options={['virtio', 'ide', 'sata'].map(same)}
                  onChange={(v) => set({ disk_bus: v as VmConfig['disk_bus'] })}
                />
              </>
            ) : (
              <>
                {(kind.chassis?.length ?? 0) > 1 && (
                  <Pick
                    label="Chassis" value={vm.chassis ?? ''} disabled={locked} options={(kind.chassis ?? []).map((c) => same(c.name))}
                    onChange={(v) => set({ chassis: v, slots: [], wics: [] })}
                  />
                )}
                {Array.from({ length: chassis?.slots ?? 0 }, (_, i) => (i === 0 && chassis?.slot0 ? null : (
                  <Pick
                    key={i} label={`Slot ${i}`} value={vm.slots?.[i] ?? ''} disabled={locked}
                    options={[{ value: '', label: 'Empty' }, ...(kind.modules ?? []).map(same)]}
                    onChange={(v) => set({
                      slots: Array.from({ length: chassis?.slots ?? 0 }, (_x, n) => (n === i ? v || null : vm.slots?.[n] ?? null)),
                    })}
                  />
                )))}
                {(kind.wics?.length ?? 0) > 0 && [0, 1, 2].filter((i) => i <= (vm.wics?.length ?? 0)).map((i) => (
                  <Pick
                    key={`w${i}`} label={`WIC ${i}`} value={vm.wics?.[i] ?? ''} disabled={locked}
                    options={[{ value: '', label: 'Empty' }, ...(kind.wics ?? []).map(same)]}
                    onChange={(v) => {
                      const wics = [...(vm.wics ?? [])];
                      if (v) wics[i] = v; else wics.splice(i, 1);
                      set({ wics });
                    }}
                  />
                ))}
                <label className="col-span-2 block space-y-1">
                  <span className="text-[11px] font-medium text-fg/40">Idle-PC (lowers CPU use)</span>
                  <span className="flex gap-1.5">
                    <input
                      key={vm.idle_pc ?? ''} className={inputCls} defaultValue={vm.idle_pc ?? ''} placeholder="0x60a1b2c3" disabled={locked}
                      onBlur={(e) => e.target.value.trim().toLowerCase() !== (vm.idle_pc ?? '') && set({ idle_pc: e.target.value.trim().toLowerCase() || null })}
                    />
                    <button type="button" className={btnCls} disabled={!running || searching} onClick={() => void findIdle()} title="Start the router and wait for its prompt first">
                      <Search className="h-3.5 w-3.5" />{searching ? 'Searching…' : 'Find idle-PC'}
                    </button>
                  </span>
                </label>
                {idle && (
                  <div className="col-span-2 flex flex-wrap gap-1.5 text-[11px] text-fg/60">
                    {idle.slice(0, 5).map((c) => (
                      <button key={c.value} type="button" className="rounded border border-fg/15 px-1.5 py-0.5 font-mono hover:border-fg/40" onClick={() => { set({ idle_pc: c.value }); setIdle(null); }}>
                        {c.value} ({c.count}){c.applied ? ' · in use' : ''}
                      </button>
                    ))}
                    <span>The first value is in use now; click a value to keep it after a restart.</span>
                  </div>
                )}
              </>
            )}
          </div>}

          {limits && usage && !isVbox && (
            <p className={`text-[11px] ${total > limits.ram_mb ? 'text-danger' : 'text-fg/50'}`}>
              Your VMs {running ? 'use' : 'would use'} {total} of {limits.ram_mb} MB RAM allowed. This computer has {limits.host_ram_mb} MB
              {host.free_ram_mb != null ? `, ${host.free_ram_mb} MB free` : ''}.
            </p>
          )}

          <div className="flex gap-1.5">
            {running ? (
              <>
                <button type="button" className={btnCls} disabled={busy || !status?.mine} onClick={() => void act('stop')}><Square className="h-3.5 w-3.5" />{busy ? 'Working…' : 'Stop'}</button>
                <button type="button" className={btnCls} disabled={busy || !status?.mine} onClick={() => void act('reload')}><RotateCw className="h-3.5 w-3.5" />Restart</button>
              </>
            ) : (
              <button type="button" className={btnCls} disabled={busy || !!problem || !image} onClick={() => void act('start')}><Play className="h-3.5 w-3.5" />{busy ? 'Starting…' : 'Start'}</button>
            )}
            {!isVbox && <button
              type="button" className={btnCls} disabled={locked || !status?.disk_mb} title="Erase what this VM saved; your image is not touched"
              onClick={() => setConfirmErase(true)}
            >
              <Trash2 className="h-3.5 w-3.5" />Erase disk{status?.disk_mb ? ` (${status.disk_mb} MB)` : ''}
            </button>}
          </div>
          {running && !status?.mine && <p className="text-[11px] text-fg/50">Another user started this VM.</p>}
          {(error ?? status?.error) && <p role="alert" className="text-xs text-danger">{error ?? status?.error}</p>}

          {status && status.ports.length > 0 && (
            <ul className="space-y-0.5 text-[11px] text-fg/60" aria-label="VM ports">
              {status.ports.filter((p) => p.interface).map((p) => (
                <li key={p.nic}>
                  <span className="font-mono text-fg/80">{p.name}</span> = {p.interface}
                  {p.peer && `, to ${p.peer}${p.connected ? ' (connected)' : ''}`}
                  {p.why && <span className={`block ${p.connected ? 'text-fg/50' : 'text-warning'}`}>{p.why}</span>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {confirmErase && (
        <ConfirmDialog
          danger
          title="Erase the saved disk?"
          message={`Everything ${node.name} saved (its configuration too) is deleted and cannot be restored. Your image file is not touched.`}
          confirmLabel="Erase disk"
          onCancel={() => setConfirmErase(false)}
          onConfirm={() => {
            setConfirmErase(false);
            vmApi.eraseDisk(node.id).catch((e: ApiError) => setError(e.message)).finally(() => {
              void queryClient.invalidateQueries({ queryKey: ['vm', node.id] });
              void queryClient.invalidateQueries({ queryKey: ['vm-host'] });
            });
          }}
        />
      )}
    </section>
  );
}
