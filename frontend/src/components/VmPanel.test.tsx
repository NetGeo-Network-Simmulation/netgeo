import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { emulationImagesApi, vmApi, type EmulationImage, type VmHost, type VmKind, type VmStatus } from '@/api/client';
import type { NodeModel } from '@/api/types';
import { VmPanel, defaultVm, virtualBoxVm, vmProblem } from './VmPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const chr: VmKind = {
  key: 'chr', label: 'RouterOS CHR', engine: 'qemu', nos: 'routeros', ram_mb: 1024, vcpus: 1, nic_model: 'virtio-net-pci',
  nics: 8, disk_bus: 'virtio', vendor_url: '', doc: '', verified: true, note: '',
};
const c3725: VmKind = {
  ...chr, key: 'c3725', engine: 'dynamips', label: 'Dynamips c3725', ram_mb: 128, default_chassis: '3725',
  chassis: [{ name: '3725', slots: 3, slot0: 'GT96100-FE' }], modules: ['NM-1FE-TX'], wics: ['WIC-1T'],
};
const host: VmHost = {
  enabled: true, reason: null, kinds: [chr, c3725], qemu: true, kvm: 'ok', dynamips: true, sandbox: true, free_ram_mb: 8000,
  limits: { vms: 8, ram_mb: 2000, vcpus: 8, disk_mb: 20000, host_ram_mb: 14000 }, usage: { vms: 1, ram_mb: 512, vcpus: 1, disk_mb: 0 },
};
const image: EmulationImage = {
  id: 'img1', owner: 'a', image_ref: 'chr.img', image_id: 'x', digest: '', kind: 'chr', license_class: 'eula', registered: '',
  eula_ack: { user: 'a', time: '', text_hash: '', url: '' },
};
const status = (p: Partial<VmStatus> = {}): VmStatus => ({
  node_id: 'n1', state: 'stopped', error: null, boot: null, disk_mb: 0, rss_mb: null, mine: true, ports: [], ...p,
});
const node = (vm: NodeModel['vm'] = null) => ({ id: 'n1', project_id: 'p', name: 'r1', kind: 'router', nos: 'routeros', mode: 'emul', vm, interfaces: [] }) as unknown as NodeModel;

let root: Root | undefined;
let el: HTMLDivElement | undefined;
const patch = vi.fn();

async function render(n: NodeModel, h: VmHost = host, st: VmStatus = status()) {
  vi.spyOn(vmApi, 'host').mockResolvedValue(h);
  vi.spyOn(vmApi, 'status').mockResolvedValue(st);
  vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([image]);
  el = document.createElement('div');
  document.body.append(el);
  root = createRoot(el);
  await act(async () => {
    root!.render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><VmPanel node={n} patch={patch} /></QueryClientProvider>);
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
}
const btn = (text: string) => Array.from(document.querySelectorAll('button')).find((b) => b.textContent?.trim().startsWith(text)) as HTMLButtonElement;

afterEach(() => {
  if (root) act(() => root!.unmount());
  el?.remove();
  root = undefined;
  vi.restoreAllMocks();
  patch.mockReset();
});

describe('VmPanel', () => {
  it('offers VirtualBox machines even where NetGeo cannot run its own', async () => {
    const vboxKind: VmKind = { ...chr, key: 'virtualbox', engine: 'virtualbox', label: 'VirtualBox machine' };
    const machine = { uuid: 'u-1', name: 'router-mikrotik', ram_mb: 1024, cpus: 2, adapters: 4, state: 'poweroff', os: '' };
    vi.spyOn(vmApi, 'virtualbox').mockResolvedValue({ reason: null, machines: [machine] });
    const windows: VmHost = { enabled: false, reason: 'Virtual machines run in Linux.', kinds: [vboxKind], virtualbox: { reason: null } };
    expect(virtualBoxVm(vboxKind, machine)).toMatchObject({ kind: 'virtualbox', image: 'u-1', nics: 4, ram_mb: 1024 });
    await render(node(virtualBoxVm(vboxKind, machine)), windows);
    await act(async () => { await new Promise((r) => setTimeout(r, 10)); }); // the list is asked after the host answers
    expect(el!.textContent).toContain('4 network adapters');
    expect(el!.textContent).toContain('run the engine in Linux');
    expect(btn('Erase disk')).toBeUndefined();
    expect(btn('Start').disabled).toBe(false);
    expect(vmProblem({ ...windows, virtualbox: { reason: 'VirtualBox is not installed on this computer.' } }, vboxKind)).toContain('not installed');
  });

  it('explains instead of offering VMs where they cannot run', async () => {
    await render(node(), { enabled: false, reason: 'Virtual machines need Linux with KVM.', kinds: [] });
    expect(el!.textContent).toBe('Virtual machines need Linux with KVM.');
  });

  it('names each missing prerequisite in plain words', () => {
    expect(vmProblem(host, chr)).toBeNull();
    expect(vmProblem({ ...host, qemu: false }, chr)).toContain('QEMU is not installed');
    expect(vmProblem({ ...host, kvm: 'denied' }, chr)).toContain("'kvm' group");
    expect(vmProblem({ ...host, kvm: 'missing' }, chr)).toContain('BIOS');
    expect(vmProblem({ ...host, dynamips: false }, c3725)).toContain('Dynamips is not installed');
    expect(vmProblem({ ...host, sandbox: false }, c3725)).toContain('bubblewrap');
    expect(vmProblem({ ...host, kvm: 'denied' }, c3725)).toBeNull();
  });

  it('shows the total against the limit and the computer, and starts', async () => {
    const action = vi.spyOn(vmApi, 'action').mockResolvedValue(status({ state: 'running', rss_mb: 160, boot: 1 }));
    await render(node(defaultVm(chr, 'img1')));
    expect(el!.textContent).toContain('would use 1536 of 2000 MB RAM allowed. This computer has 14000 MB, 8000 MB free');
    await act(async () => { btn('Start').click(); await Promise.resolve(); });
    expect(action).toHaveBeenCalledWith('n1', 'start');
  });

  it('shows the backend refusal as it is', async () => {
    vi.spyOn(vmApi, 'action').mockRejectedValue({ status: 422, code: 'VM_NO_RAM', message: 'Not enough free memory on this computer' });
    await render(node(defaultVm(chr, 'img1')));
    await act(async () => { btn('Start').click(); await new Promise((r) => setTimeout(r, 10)); });
    expect(el!.textContent).toContain('Not enough free memory on this computer');
  });

  it('cannot start without an image, and locks settings while running', async () => {
    await render(node(defaultVm(chr, null)));
    expect(el!.textContent).toContain('This device has no image');
    expect(btn('Start').disabled).toBe(true);
    act(() => root!.unmount());
    el!.remove();
    await render(node(defaultVm(chr, 'img1')), host, status({
      state: 'running', boot: 5, ports: [
        { nic: 0, name: 'ether1', interface_id: 'i', interface: 'eth0', peer: 'pc', connected: false, why: 'pc is simulated; not possible yet', rx: 0, tx: 0, drops: 0 }],
    }));
    expect((el!.querySelector('input[type="number"]') as HTMLInputElement).disabled).toBe(true);
    expect(el!.textContent).toContain('pc is simulated');
    expect(btn('Stop')).toBeTruthy();
  });

  it('offers Dynamips slots, WICs and idle-PC candidates', async () => {
    vi.spyOn(vmApi, 'idlePc').mockResolvedValue([{ value: '0x60c08728', count: 75 }]);
    await render(node({ ...defaultVm(c3725, 'img1') }), host, status({ state: 'running', boot: 1 }));
    expect(el!.textContent).toContain('Slot 1');
    expect(el!.textContent).not.toContain('Slot 0'); // built in
    await act(async () => { btn('Find idle-PC').click(); await new Promise((r) => setTimeout(r, 10)); });
    await act(async () => { btn('0x60c08728').click(); });
    expect(patch).toHaveBeenCalledWith({ vm: expect.objectContaining({ idle_pc: '0x60c08728' }) });
  });

  it('erases the saved disk only after confirmation', async () => {
    const erase = vi.spyOn(vmApi, 'eraseDisk').mockResolvedValue(undefined);
    await render(node(defaultVm(chr, 'img1')), host, status({ disk_mb: 3.5 }));
    await act(async () => { btn('Erase disk (3.5 MB)').click(); });
    expect(erase).not.toHaveBeenCalled();
    const confirm = Array.from(document.querySelectorAll('button')).filter((b) => b.textContent === 'Erase disk').at(-1)!;
    await act(async () => { confirm.click(); await Promise.resolve(); });
    expect(erase).toHaveBeenCalledWith('n1');
  });
});
