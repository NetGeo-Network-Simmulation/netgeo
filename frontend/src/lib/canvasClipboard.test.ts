import { beforeEach, describe, expect, it, vi } from 'vitest';

const calls: string[] = [];
let failNodeCreate = 0;
vi.mock('@/api/client', () => ({
  nodesApi: {
    create: vi.fn(async (b: Record<string, unknown>) => {
      if (failNodeCreate && --failNodeCreate === 0) throw { message: 'disk full' };
      calls.push(`node+${b.name}`);
      return { ...b, status: 'stopped', config_ref: null };
    }),
    remove: vi.fn(async (id: string) => { calls.push(`node-${id}`); }),
    update: vi.fn(async () => ({})),
    move: vi.fn(async () => ({})),
  },
  linksApi: {
    get: vi.fn(async () => { throw new Error('not stored'); }),
    create: vi.fn(async (b: Record<string, unknown>) => { calls.push(`link+${b.a_iface}>${b.b_iface}`); return b; }),
    remove: vi.fn(async (id: string) => { calls.push(`link-${id}`); }),
  },
  powerFeedsApi: { list: vi.fn(async () => []), create: vi.fn(async () => ({})) },
  physicalApi: { createCable: vi.fn(async () => { calls.push('cable+'); return {}; }) },
}));

import { copyNodes, deleteNodesNow, nodesEntry, nodeSnapshot, pasteClip } from './canvasEdits';
import { useTopologyStore } from '@/store/topologyStore';
import type { LinkModel, NodeModel } from '@/api/types';

const iface = (id: string, node_id: string, peer: string | null, ip: string[] = []) => ({ id, node_id, name: id, type: 'eth' as const, ip, mac: '', speed: 1000, mtu: 1500, peer_link_id: peer, admin_enabled: true, poe_enabled: false });
const node = (id: string, ifs: ReturnType<typeof iface>[]): NodeModel => ({ id, project_id: 'p', name: id, kind: 'router', nos: 'ios', mode: 'sim', x: 100, y: 200, interfaces: ifs, config_ref: null, status: 'stopped', intent: { console_config: `hostname ${id}`, ospf: { area: 0 } } });
const link = (id: string, a: string, b: string): LinkModel => ({ id, project_id: 'p', a_iface: a, b_iface: b, type: 'copper', bandwidth: 1000, delay: 1, loss: 0, mtu: 1500, status: 'up' });

describe('copy / paste / duplicate and multi-delete (RC24 T-01, T-11)', () => {
  beforeEach(() => {
    calls.length = 0;
    failNodeCreate = 0;
    useTopologyStore.setState({
      nodes: new Map([
        ['a', node('a', [iface('a1', 'a', 'l1', ['10.0.0.1/30']), iface('a2', 'a', 'l2')])],
        ['b', node('b', [iface('b1', 'b', 'l1', ['10.0.0.2/30'])])],
        ['c', node('c', [iface('c1', 'c', 'l2')])],
      ]),
      links: new Map([['l1', link('l1', 'a1', 'b1')], ['l2', link('l2', 'a2', 'c1')]]),
      selectedNodeIds: [],
    });
  });

  it('copies the devices with their config and only the links between them', () => {
    const clip = copyNodes(['a', 'b'])!;
    expect(clip.nodes.map((n) => n.id)).toEqual(['a', 'b']);
    expect(clip.links.map((l) => l.id)).toEqual(['l1']); // l2 goes to c, which was not copied
    expect(clip.nodes[0]?.intent).toEqual({ console_config: 'hostname a', ospf: { area: 0 } });
  });

  it('paste creates new ids, keeps config and IPs, recables the inner link and offsets the position; undo removes them', async () => {
    const clip = copyNodes(['a', 'b'])!;
    const snaps = await pasteClip(clip, 'p', 48);
    expect(snaps).toHaveLength(2);
    const [a2, b2] = snaps.map((s) => s.node);
    expect(a2!.id).not.toBe('a');
    expect(a2!.x).toBe(148);
    expect(a2!.intent).toEqual(clip.nodes[0]!.intent);
    expect(a2!.interfaces[0]!.ip).toEqual(['10.0.0.1/30']);
    expect(a2!.interfaces.every((i) => i.peer_link_id === null && !['a1', 'a2'].includes(i.id))).toBe(true);
    expect(calls).toEqual(['node+a', 'node+b', `link+${a2!.interfaces[0]!.id}>${b2!.interfaces[0]!.id}`]);
    const entry = nodesEntry('Paste 2 devices', snaps, true);
    calls.length = 0;
    await entry.undo();
    expect(calls).toEqual([`node-${a2!.id}`, `node-${b2!.id}`]);
    calls.length = 0;
    await entry.redo();
    expect(calls.filter((c) => c.startsWith('node+'))).toHaveLength(2);
    expect(calls.filter((c) => c.startsWith('link+'))).toHaveLength(1); // the inner link once, after both ends exist
  });

  it('a paste that fails half way removes what it added (nothing half-pasted without an undo step)', async () => {
    failNodeCreate = 2;
    await expect(pasteClip(copyNodes(['a', 'b'])!, 'p', 48)).rejects.toEqual({ message: 'disk full' });
    expect(calls[0]).toBe('node+a');
    expect(calls[1]).toMatch(/^node-/);
  });

  it('undo of a multi-delete restores every device before any link between them', async () => {
    const snaps = ['a', 'b', 'c'].map((id) => nodeSnapshot(id)!);
    await deleteNodesNow(['a', 'b', 'c']);
    expect(useTopologyStore.getState().nodes.size).toBe(0);
    calls.length = 0;
    await nodesEntry('Delete 3 devices', snaps, false).undo();
    expect(calls.slice(0, 3)).toEqual(['node+a', 'node+b', 'node+c']);
    expect(calls.filter((c) => c.startsWith('link+')).sort()).toEqual(['link+a1>b1', 'link+a2>c1']);
  });

  it('selectNodes keeps the single-device fields consistent', () => {
    const s = useTopologyStore.getState();
    s.selectNodes(['a', 'b']);
    expect(useTopologyStore.getState()).toMatchObject({ selectedNodeIds: ['a', 'b'], selectedNodeId: null });
    s.selectNodes(['b']);
    expect(useTopologyStore.getState()).toMatchObject({ selectedNodeIds: ['b'], selectedNodeId: 'b' });
    s.select({ nodeId: null });
    expect(useTopologyStore.getState().selectedNodeIds).toEqual([]);
    s.selectNodes(['a', 'c']);
    useTopologyStore.getState().removeNode('a');
    expect(useTopologyStore.getState().selectedNodeIds).toEqual(['c']);
  });
});
