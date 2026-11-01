import { describe, expect, it, vi } from 'vitest';
import { mockPanelSource } from './panelState';
import { startPanelFeed } from '@/lib/three/panelFeed';
import type { DeviceInstancer } from '@/lib/three/deviceInstancing';

describe('panel-state mock (stands in for the backend contract)', () => {
  it('is deterministic and follows the [link, act, speed, duplex] contract', async () => {
    const src = mockPanelSource(() => ['eth0', 'eth1', 'eth2', 'eth3']);
    const a = await src.snapshot(['n1']);
    const b = await src.snapshot(['n1']);
    expect(a.nodes.n1).toEqual(b.nodes.n1);
    for (const p of Object.values(a.nodes.n1!.ports)) {
      expect(p).toHaveLength(4);
      expect(p[0]).toBeGreaterThanOrEqual(0); expect(p[1]).toBeLessThanOrEqual(3); expect(p[2]).toBeLessThanOrEqual(7);
      if (!p[0]) expect(p[1]).toBe(0);
    }
    expect(a.nodes.n1!.screen!.lines.length).toBeGreaterThan(0);
  });
});

describe('startPanelFeed', () => {
  it('re-subscribes only when the set of detailed devices changes, and pushes snapshot + deltas', async () => {
    vi.useFakeTimers();
    let nodes = ['b', 'a'];
    const applied: string[][] = [];
    const inst = { activeNodes: () => nodes, applyStates: (n: Record<string, unknown>) => applied.push(Object.keys(n)) } as unknown as DeviceInstancer;
    const subs: string[][] = [];
    const unsub = vi.fn();
    const src = {
      snapshot: async (n: string[]) => ({ t: 0, nodes: Object.fromEntries(n.map((x) => [x, {}])) }),
      subscribe: (n: string[]) => { subs.push(n); return unsub; },
      action: async () => undefined,
    } as never;
    const stop = startPanelFeed(inst, src);
    await vi.advanceTimersByTimeAsync(10);
    expect(subs).toEqual([['a', 'b']]);
    expect(applied).toEqual([['a', 'b']]);
    await vi.advanceTimersByTimeAsync(2000);
    expect(subs).toHaveLength(1); // unchanged set => no resubscribe
    nodes = ['a', 'b', 'c'];
    await vi.advanceTimersByTimeAsync(600);
    expect(subs[1]).toEqual(['a', 'b', 'c']);
    expect(unsub).toHaveBeenCalledTimes(1);
    stop();
    expect(unsub).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });
});
