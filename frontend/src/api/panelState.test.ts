import { describe, expect, it, vi } from 'vitest';
import { mergePanelDelta, mockPanelSource, SPEED_LABEL, type PanelDeltaFrame, type PanelNodeState } from './panelState';
import { startPanelFeed } from '@/lib/three/panelFeed';
import type { DeviceInstancer } from '@/lib/three/deviceInstancing';
import recorded from './__fixtures__/panel-state.recorded.json';
import { LED_COLOR, LedPanel, type LedSlot } from '@/lib/three/ledPanel';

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

// Recorded from the real backend handler (app.services.panel.panel_state, tests/test_panel_state.py seed):
// n0 up 100G + uid blink, n1 100G/40G, n2 40G, n3 booting, n4 powered off.

describe('real panel-state response through the LED mapping', () => {
  const snap = recorded as unknown as { t: number; nodes: Record<string, PanelNodeState> };
  const slots: LedSlot[] = [
    { index: 0, kind: 'sys', sys: 'sys' }, { index: 1, kind: 'sys', sys: 'psu1' }, { index: 2, kind: 'sys', sys: 'uid', palette: 'led-blue' },
    { index: 3, kind: 'link', port: 1 }, { index: 4, kind: 'act', port: 1 }, { index: 5, kind: 'link', port: 2 },
  ];
  const lights = (id: string) => {
    const p = new LedPanel(1);
    p.applyNode(0, slots, snap.nodes[id]!, 'Ubiquiti', (o) => `p${o - 1}`);
    return (i: number) => [...p.data.slice(i * 4, i * 4 + 3)];
  };

  it('speed codes: 7 = 100G+, 6 = 40G (not the old 25G/40G+ guess)', () => {
    expect(SPEED_LABEL[7]).toBe('100G+');
    expect(SPEED_LABEL[6]).toBe('40G');
    expect(snap.nodes.n0!.ports.p1).toEqual([1, 0, 7, 1]);
  });

  it('powered node: sys green, uid "blink" -> blinking blue, link LED solid by speed, down port off', () => {
    const l = lights('n0');
    expect(l(0)).toEqual([1, LED_COLOR.green, 0]);
    expect(l(2)).toEqual([2, LED_COLOR.blue, 16]);
    expect(l(3)).toEqual([0, 0, 0]); // p0 link=0
    expect(l(5)).toEqual([1, LED_COLOR.blue, 0]); // p1 100G on a Ubiquiti = blue
  });

  it('booting node keeps its sys LED blinking while every port is dark; powered-off node is fully dark', () => {
    const b = lights('n3');
    expect(b(0)).toEqual([2, LED_COLOR.green, 16]);
    expect([3, 4, 5].map((i) => b(i)[0])).toEqual([0, 0, 0]);
    const o = lights('n4');
    expect([0, 1, 2, 3, 4, 5].map((i) => o(i)[0])).toEqual([0, 0, 0, 0, 0, 0]);
  });

  it('a WS port delta merges into the snapshot baseline without losing leds/power/screen', () => {
    const last = structuredClone(snap.nodes);
    const f: PanelDeltaFrame = { type: 'panel', t: 1, d: { n0: { ports: { p0: [1, 3, 4, 1] } }, ghost: { ports: {} } } };
    const out = mergePanelDelta(last, f);
    expect(Object.keys(out.nodes)).toEqual(['n0']); // unknown node skipped
    expect(out.nodes.n0!.ports).toEqual({ p0: [1, 3, 4, 1], p1: [1, 0, 7, 1] });
    expect(out.nodes.n0!.leds.uid).toBe('blink');
    expect(out.nodes.n0!.screen!.lines[0]).toBe('n0');
  });
});
