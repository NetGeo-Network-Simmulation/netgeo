import { beforeEach, describe, expect, it, vi } from 'vitest';

const calls: string[] = [];
let lastCreated: Record<string, unknown> = {};
vi.mock('@/api/client', () => ({
  nodesApi: {
    create: vi.fn(async (b: Record<string, unknown>) => { calls.push(`node+${b.id}`); lastCreated = { ...b, status: 'stopped', config_ref: null }; return lastCreated; }),
    remove: vi.fn(async (id: string) => { calls.push(`node-${id}`); }),
    update: vi.fn(async (id: string, p: Record<string, unknown>) => { calls.push(`patch ${id} ${Object.keys(p)}`); return { ...lastCreated, id, ...p }; }),
    move: vi.fn(async () => ({})),
  },
  linksApi: {
    get: vi.fn(async () => { throw new Error('not stored'); }),
    create: vi.fn(async (b: Record<string, unknown>) => {
      calls.push(`link+${b.id}`);
      if (b.id === 'bad') throw { message: 'share no cable medium' };
      return b;
    }),
    remove: vi.fn(async (id: string) => { calls.push(`link-${id}`); }),
  },
  powerFeedsApi: {
    list: vi.fn(async () => [{ id: 'f1', from_node_id: 'pdu', to_node_id: 'a', side: 'A' }, { id: 'f2', from_node_id: 'pdu', to_node_id: 'z', side: 'A' }]),
    create: vi.fn(async (b: Record<string, unknown>) => { calls.push(`feed+${b.to_node_id}`); return b; }),
  },
  physicalApi: { createCable: vi.fn(async () => { calls.push('cable+'); return {}; }) },
}));

import { nodeEntry, nodeSnapshot, withFeeds } from './canvasEdits';
import { useTopologyStore } from '@/store/topologyStore';
import type { LinkModel, NodeModel } from '@/api/types';

const iface = (id: string, node_id: string, peer: string | null) => ({ id, node_id, name: id, type: 'eth' as const, ip: [], mac: '', speed: 1000, mtu: 1500, peer_link_id: peer, admin_enabled: true, poe_enabled: false });
const node = (id: string, ifs: ReturnType<typeof iface>[]): NodeModel => ({ id, project_id: 'p', name: id, kind: 'router', nos: 'forgeos', mode: 'sim', x: 10, y: 20, interfaces: ifs, config_ref: null, status: 'stopped', rack_id: 'rack1', ru_start: 3, ru_span: 1 });
const link = (id: string, a: string, b: string): LinkModel => ({ id, project_id: 'p', a_iface: a, b_iface: b, type: 'copper', bandwidth: 1000, delay: 1, loss: 0, mtu: 1500, status: 'up' });

describe('canvas undo steps for devices (F-07)', () => {
  beforeEach(() => {
    calls.length = 0;
    useTopologyStore.setState({
      nodes: new Map([['a', node('a', [iface('a1', 'a', 'l1')])], ['b', node('b', [iface('b1', 'b', 'l1')])]]),
      links: new Map([['l1', link('l1', 'a1', 'b1')]]),
    });
  });

  it('undo of a delete brings the device back under its id, in its rack slot, with its link', async () => {
    const entry = nodeEntry('Delete a', nodeSnapshot('a')!, false);
    useTopologyStore.getState().removeNode('a');
    await entry.undo();
    expect(calls).toEqual(['node+a', 'patch a rack_id,ru_start,ru_span', 'link+l1']);
    expect(useTopologyStore.getState().nodes.has('a')).toBe(true);
    expect(useTopologyStore.getState().links.has('l1')).toBe(true);
    calls.length = 0;
    await entry.redo();
    expect(calls).toEqual(['node-a']);
    expect(useTopologyStore.getState().nodes.has('a')).toBe(false);
  });

  it('brings back the modules, the power switch and the power cords', async () => {
    const dark = { ...node('a', []), installed_modules: [{ part: 'psu', slot_id: 'PSU1' }], power_state: 'off' } as unknown as NodeModel;
    useTopologyStore.setState({ nodes: new Map([['a', dark]]), links: new Map() });
    const entry = nodeEntry('Delete a', await withFeeds(nodeSnapshot('a')!), false);
    useTopologyStore.getState().removeNode('a');
    await entry.undo();
    expect(lastCreated).toMatchObject({ installed_modules: [{ part: 'psu', slot_id: 'PSU1' }], power_state: 'off' });
    expect(calls).toContain('feed+a');
    expect(calls).not.toContain('feed+z');
  });

  it('a link that no longer validates does not keep the device from coming back', async () => {
    useTopologyStore.setState({ links: new Map([['bad', link('bad', 'a1', 'b1')]]) });
    const seen = vi.fn();
    window.addEventListener('netgeo:notify-error', seen);
    const entry = nodeEntry('Delete a', nodeSnapshot('a')!, false);
    useTopologyStore.getState().removeNode('a');
    await entry.undo();
    window.removeEventListener('netgeo:notify-error', seen);
    expect(useTopologyStore.getState().nodes.has('a')).toBe(true);
    expect(seen).toHaveBeenCalledTimes(1);
  });
});
