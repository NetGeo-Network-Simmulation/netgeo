import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { deviceTypesApi, nodesApi, physicalApi } from '@/api/client';
import type { Interface, LinkModel, NodeModel } from '@/api/types';
import { useHistoryStore } from '@/store/historyStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useUiStore } from '@/store/uiStore';
import { PropertiesPanel } from './PropertiesPanel';

const port = (n: number, ip: string[] = [], peer: string | null = null) => ({ id: `p${n}`, node_id: 'r', name: `ge${n}`, type: 'eth', speed: 1000, mtu: 1500, mac: '', ip, admin_enabled: true, poe_enabled: false, peer_link_id: peer }) as Interface;
const router = (interfaces: Interface[]) => ({ id: 'r', project_id: 'p', name: 'R1', kind: 'router', nos: 'ios', mode: 'sim', x: 0, y: 0, interfaces, config_ref: null, status: 'stopped' }) as NodeModel;
const store = () => useTopologyStore.getState();
const input = (label: string) => document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
const type = (label: string, value: string) => act(async () => {
  const el = input(label);
  el.focus();
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.blur();
});

let root: Root;
beforeEach(async () => {
  vi.spyOn(deviceTypesApi, 'list').mockResolvedValue([]);
  vi.spyOn(physicalApi, 'listSites').mockResolvedValue([]);
  useUiStore.setState({ projectId: 'p' });
  useHistoryStore.setState({ projectId: 'p', past: [], future: [], busy: false });
  store().loadSnapshot({ nodes: [router([port(1), port(2)])], links: [], annotations: [] } as never);
  store().select({ nodeId: 'r' });
  root = createRoot(document.body.appendChild(document.createElement('div')));
  await act(async () => root.render(<QueryClientProvider client={new QueryClient()}><PropertiesPanel /></QueryClientProvider>));
});
afterEach(() => { act(() => root.unmount()); document.body.innerHTML = ''; vi.restoreAllMocks(); });

describe('device panel edits', () => {
  it('undoes the address of one port and keeps what the console set on another since', async () => {
    const update = vi.spyOn(nodesApi, 'update').mockImplementation(async (_id, p) => ({ ...store().nodes.get('r')!, ...p }) as NodeModel);
    await type('IP address for ge1', '10.0.0.1/24');
    await act(async () => store().applyEvent({ type: 'node.updated', node: router([port(1, ['10.0.0.1/24']), port(2, ['172.16.0.1/24'])]) }));
    expect(input('IP address for ge2').value).toBe('172.16.0.1/24');
    await act(async () => useHistoryStore.getState().undo());
    expect(update.mock.lastCall![1].interfaces!.map((i) => i.ip)).toEqual([[], ['172.16.0.1/24']]);
    expect(input('IP address for ge1').value).toBe('');
  });

  it('takes a refused name back and leaves no undo step', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(nodesApi, 'update').mockRejectedValue({ status: 409, message: "another device is already named 'R2'" });
    await type('Hostname', 'R2');
    expect(store().nodes.get('r')!.name).toBe('R1');
    expect(document.body.textContent).toContain('already named');
    expect(useHistoryStore.getState().past).toHaveLength(0);
  });
});

describe('ports of a removed cable', () => {
  const link = { id: 'l', project_id: 'p', a_iface: 'p1', b_iface: 'q1' } as LinkModel;
  const pc = { ...router([{ ...port(1, [], 'l'), id: 'q1', node_id: 'q' }]), id: 'q' } as NodeModel;
  it.each<[string, () => void]>([
    ['deleted here', () => store().removeLink('l')],
    ['deleted elsewhere', () => store().applyEvent({ type: 'link.deleted', link_id: 'l' })],
    ['gone with its device', () => store().removeNode('q')],
    ['gone with its device elsewhere', () => store().applyEvent({ type: 'node.deleted', node_id: 'q' })],
  ])('are free again when it is %s', async (_how, remove) => {
    await act(async () => { store().loadSnapshot({ nodes: [router([port(1, [], 'l'), port(2, [], 'other')]), pc], links: [link], annotations: [] } as never); remove(); });
    expect(store().nodes.get('r')!.interfaces.map((i) => i.peer_link_id)).toEqual([null, 'other']);
    expect(store().links.size).toBe(0);
  });
});
