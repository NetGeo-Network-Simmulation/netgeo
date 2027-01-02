import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { wslApi, type WslHost, type WslStatus } from '@/api/client';
import { vmStatuses } from '@/components/canvas/TopologyCanvas';
import { WslEngine, wslFixable, wslGaps } from './WslEngine';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const host: WslHost = {
  supported: true, active: null, error: null, job: { distro: null, state: 'idle', log: [] },
  distros: [{ name: 'Fedora', default: true }, { name: 'Ubuntu', default: false }],
};
const full: WslStatus = {
  name: 'Fedora', os: 'Fedora 44', user: 'me', python: '3.14', ready: true, prepared: true, problem: null, kvm: 'ok', qemu: true, dynamips: true,
  sandbox: true, manager: 'dnf', packages: ['qemu-img'],
};
const switchTo = vi.fn().mockResolvedValue({ restarting: true });
let root: Root | undefined;

async function render(h: WslHost, s: WslStatus = full) {
  vi.spyOn(wslApi, 'host').mockResolvedValue(h);
  vi.spyOn(wslApi, 'status').mockResolvedValue(s);
  (window as { pywebview?: unknown }).pywebview = { api: { switch_runtime_profile: switchTo } };
  const el = document.body.appendChild(document.createElement('div'));
  root = createRoot(el);
  await act(async () => { root!.render(<QueryClientProvider client={new QueryClient()}><WslEngine /></QueryClientProvider>); });
  for (let i = 0; i < 3; i++) await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
}
const button = (text: string) => Array.from(document.querySelectorAll('button')).find((b) => b.textContent?.includes(text));

afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = '';
  delete (window as { pywebview?: unknown }).pywebview;
  vi.restoreAllMocks();
  switchTo.mockClear();
});

describe('WslEngine', () => {
  it('switches to the chosen Linux', async () => {
    await render(host);
    expect(document.body.textContent).toContain('has everything virtual machines need');
    expect(button('Install what is missing')).toBeUndefined();
    await act(async () => button('Run the engine in Fedora')!.click());
    expect(switchTo).toHaveBeenCalledWith('native-wsl', 'Fedora', false);
  });

  it('names what is missing and the packages before installing anything', async () => {
    const install = vi.spyOn(wslApi, 'install').mockResolvedValue({ distro: 'Fedora', state: 'running', log: [] });
    await render(host, { ...full, qemu: false });
    expect(document.body.textContent).toContain('QEMU is not installed.');
    expect(document.body.textContent).toContain('qemu-img');
    expect(install).not.toHaveBeenCalled();
    await act(async () => button('Install what is missing')!.click());
    expect(install).toHaveBeenCalledWith('Fedora');
  });

  it('offers the way back from Linux, and hides itself where WSL cannot be used', async () => {
    await render({ ...host, active: 'Fedora', distros: [] });
    await act(async () => button('Go back to the Windows engine')!.click());
    expect(switchTo).toHaveBeenCalledWith('native-offline', '', false);
    await act(async () => root?.unmount());
    document.body.innerHTML = '';
    await render({ ...host, supported: false });
    expect(document.querySelector('section')).toBeNull();
  });

  it('does not offer a button that cannot help', () => {
    const noDynamips = { ...full, dynamips: false };
    expect(wslGaps(noDynamips)[0]).toContain('github.com/GNS3/dynamips');
    expect(wslFixable(noDynamips)).toBe(false);
    expect(wslFixable({ ...noDynamips, manager: 'apt-get' })).toBe(true);
    expect(wslFixable({ ...full, qemu: false, packages: [] })).toBe(false);
    expect(wslFixable({ ...full, prepared: false })).toBe(true);
  });
});

it('the canvas shows a virtual machine as its own process is', () => {
  const vm = (node_id: string, state: 'running' | 'stopped' | 'failed') => ({ data: { node_id, state } as never });
  expect(vmStatuses([vm('a', 'running'), vm('b', 'failed'), vm('c', 'stopped'), {}])).toEqual({ a: 'running', b: 'error', c: 'stopped' });
});
