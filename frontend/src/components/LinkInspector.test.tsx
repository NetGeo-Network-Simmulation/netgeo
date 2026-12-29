import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { linksApi, projectsApi } from '@/api/client';
import type { Interface, LinkModel, NodeModel } from '@/api/types';
import { useHistoryStore } from '@/store/historyStore';
import { useTopologyStore } from '@/store/topologyStore';
import { LinkInspector } from './LinkInspector';

const port = (node: string, n: number, over: Partial<Interface> = {}) => ({ id: `${node}${n}`, node_id: node, name: `${node}-ge${n}`, type: 'eth', speed: 1000, mtu: 1500, mac: '', ip: [], admin_enabled: true, poe_enabled: false, peer_link_id: null, ...over }) as Interface;
const link: LinkModel = { id: 'l', project_id: 'p', a_iface: 'a1', b_iface: 'b1', type: 'copper', bandwidth: 1000, delay: 1, loss: 0, mtu: 1500, status: 'up' };
const nodes = [['a', [port('a', 1, { peer_link_id: 'l' }), port('a', 2), port('a', 3, { peer_link_id: 'x' }), port('a', 4, { type: 'sfp' })]], ['b', [port('b', 1, { peer_link_id: 'l' }), port('b', 2)]]] as const;

let root: Root | undefined;
afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = ''; useTopologyStore.setState({ nodes: new Map(), links: new Map() }); vi.restoreAllMocks(); });

describe('moving a cable from the link panel', () => {
  it('offers the free ports that take the cable and moves the end that was picked', async () => {
    vi.spyOn(projectsApi, 'topology').mockResolvedValue({ nodes: [], links: [link], cables: [] } as never);
    const update = vi.spyOn(linksApi, 'update').mockImplementation(async (_id, p) => ({ ...link, ...p }) as LinkModel);
    useTopologyStore.setState({ nodes: new Map(nodes.map(([id, interfaces]) => [id, { id, name: id.toUpperCase(), interfaces } as unknown as NodeModel])), links: new Map([['l', link]]) });
    const host = document.body.appendChild(document.createElement('div'));
    root = createRoot(host);
    await act(async () => root!.render(<QueryClientProvider client={new QueryClient()}><LinkInspector link={link} /></QueryClientProvider>));
    await act(async () => document.querySelector<HTMLElement>('[aria-label="Port on A"]')!.click());
    const options = [...document.querySelectorAll<HTMLElement>('[role=option]')];
    expect(options.map((o) => o.textContent)).toEqual(['a-ge1', 'a-ge2']); // not the busy one, not the SFP cage
    await act(async () => { options[1]!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); options[1]!.click(); });
    expect(update).toHaveBeenCalledWith('l', expect.objectContaining({ a_iface: 'a2', b_iface: 'b1' }));
  });

  it('goes back to the old value and leaves no undo step when a change is refused', async () => {
    vi.spyOn(projectsApi, 'topology').mockResolvedValue({ nodes: [], links: [link], cables: [] } as never);
    vi.spyOn(linksApi, 'update').mockRejectedValue({ status: 422, message: 'no' });
    useHistoryStore.setState({ projectId: 'p', past: [], future: [] });
    useTopologyStore.setState({ nodes: new Map(nodes.map(([id, interfaces]) => [id, { id, name: id.toUpperCase(), interfaces } as unknown as NodeModel])), links: new Map([['l', link]]) });
    root = createRoot(document.body.appendChild(document.createElement('div')));
    await act(async () => root!.render(<QueryClientProvider client={new QueryClient()}><LinkInspector link={link} /></QueryClientProvider>));
    await act(async () => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Shut down')!.click());
    expect(useTopologyStore.getState().links.get('l')!.status).toBe('up');
    expect(useHistoryStore.getState().past).toHaveLength(0);
    expect(document.querySelector('[role=alert]')!.textContent).toContain('no');
  });
});
