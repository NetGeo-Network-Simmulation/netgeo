import { describe, expect, it, vi } from 'vitest';
import { freeSpot, packLabel, packMatches, placementCenter, placePackDevice } from './placeDevice';
import { coverInsets } from '@/components/canvas/viewInsets';
import { hierarchyLayout } from '@/components/canvas/hierarchyLayout';
import { nodesApi } from '@/api/client';
import type { DeviceType } from '@/api/client';
import type { NodeModel } from '@/api/types';

const c9300 = { id: 'cisco:cisco-c9300-48p', name: 'Cisco Catalyst 9300-48P', vendor: 'Cisco', sku: 'C9300-48P-E' } as DeviceType;

describe('packMatches', () => {
  it.each(['Cisco', '9300', 'C9300', 'c9300-48p-e', 'catalyst'])('finds C9300 by %s', (q) => expect(packMatches(c9300, q)).toBe(true));
  it('matches normalized model names across spaces and dashes (N-06)', () => {
    const udm = { id: 'ubiquiti-udm-pro', name: 'Ubiquiti UniFi Dream Machine Pro (UDM-Pro)', vendor: 'Ubiquiti', sku: 'UDM-Pro' } as DeviceType;
    expect(packMatches(udm, 'UDM Pro')).toBe(true);
    expect(packMatches(udm, 'udm-pro')).toBe(true);
  });
  it('matches the C9500-32C SKU when the palette label says Catalyst 9500-32C', () => {
    const c9500 = { id: 'switches:cisco-c9500-distribution', name: 'Cisco Catalyst 9500-32C (Distribution L3)', vendor: 'Cisco', sku: 'C9500-32C' } as DeviceType;
    expect(packMatches(c9500, 'C9500-32C')).toBe(true);
  });
  it('rejects empty and unrelated queries', () => {
    expect(packMatches(c9300, '  ')).toBe(false);
    expect(packMatches(c9300, 'mikrotik')).toBe(false);
  });
});

describe('packLabel', () => {
  it('drops vendor, brackets and spaces so the hostname is console-safe', () => {
    expect(packLabel({ name: 'Cisco Catalyst 9300-48P (IOS-XE)', vendor: 'Cisco' } as DeviceType)).toBe('Catalyst 9300-48P');
    expect(packLabel({ name: 'MikroTik CCR2116-12G-4S+', vendor: 'MikroTik' } as DeviceType)).toBe('CCR2116-12G-4S+');
    expect(packLabel({ name: 'Eaton 9PX 9PX3000RT (online UPS)', vendor: 'Eaton' } as DeviceType)).toBe('9PX3000RT');
  });
});

describe('placePackDevice', () => {
  it('does not send a vendor nos outside the API enum (panos -> 422 left a phantom node)', () => {
    const create = vi.spyOn(nodesApi, 'create').mockReturnValue(new Promise(() => {}));
    placePackDevice('p1', { id: 'firewalls:pa3410', name: 'Palo Alto PA-3410', vendor: 'Palo Alto', icon: 'firewall', nos: ['panos', 'forgeos'] } as unknown as DeviceType);
    expect(create.mock.calls[0]![0]).not.toHaveProperty('nos');
    expect(create.mock.calls[0]![0]).toMatchObject({ device_type_id: 'firewalls:pa3410', kind: 'firewall' });
  });
});

describe('placeDevice generic ports (RC22 F-15)', () => {
  it('asks the backend for the generic port set on a palette router, not on a pack device', async () => {
    const { placeDevice } = await import('./placeDevice');
    const create = vi.spyOn(nodesApi, 'create').mockReturnValue(new Promise(() => {}));
    create.mockClear();
    placeDevice('p1', 'core-router');
    expect(create.mock.calls[0]![0]).toMatchObject({ kind: 'router', seed_ports: true });
    placePackDevice('p1', { id: 'switches:x', name: 'X 1', vendor: 'X', icon: 'switch' } as unknown as DeviceType);
    expect(create.mock.calls[1]![0]).not.toHaveProperty('seed_ports');
  });
});

describe('placeDevice failure', () => {
  it('removes the optimistic node and raises an error notice when create fails', async () => {
    const { placeDevice } = await import('./placeDevice');
    const { nodesApi } = await import('@/api/client');
    const { useTopologyStore } = await import('@/store/topologyStore');
    const { NOTIFY_ERROR_EVENT } = await import('@/components/ui/Toast');
    const { deviceByKey } = await import('@/data/deviceCatalog');
    vi.spyOn(nodesApi, 'create').mockRejectedValue(new Error('Network Error'));
    const seen: string[] = [];
    window.addEventListener(NOTIFY_ERROR_EVENT, (e) => seen.push(String((e as CustomEvent).detail)));
    const before = useTopologyStore.getState().nodes.size;
    placeDevice('p1', Object.keys(deviceByKey)[0]!);
    expect(useTopologyStore.getState().nodes.size).toBe(before + 1);
    await vi.waitFor(() => expect(seen.length).toBe(1));
    expect(useTopologyStore.getState().nodes.size).toBe(before);
    expect(seen[0]).toContain('Network Error');
  });
});

describe('freeSpot (F08)', () => {
  it('spreads thirteen new nodes and the auto-layout result instead of stacking them (N-05)', () => {
    const bounds = { x0: 100, y0: 80, x1: 520, y1: 330 };
    const placed: { x: number; y: number }[] = [];
    for (let i = 0; i < 13; i++) placed.push(freeSpot({ x: 300, y: 200, bounds, avoid: [] }, placed));
    expect(new Set(placed.map((p) => `${p.x},${p.y}`)).size).toBe(13);

    const nodes = Array.from({ length: 13 }, (_, i) => ({
      id: `r${i}`, name: `CoreRouter-${i + 1}`, kind: 'router', interfaces: [],
    } as unknown as NodeModel));
    const layout = hierarchyLayout(nodes, []);
    expect(new Set([...layout.values()].map((p) => `${p.x},${p.y}`)).size).toBe(13);
  });

  it('six devices added in a row land on distinct, non-overlapping cells around the view centre', () => {
    const placed: { x: number; y: number }[] = [];
    for (let i = 0; i < 6; i++) placed.push(freeSpot({ x: 500, y: 400 }, placed));
    expect(placed[0]).toEqual({ x: 428, y: 340 }); // first one centred
    for (let i = 0; i < placed.length; i++) for (let j = i + 1; j < placed.length; j++)
      expect(Math.abs(placed[i]!.x - placed[j]!.x) >= 140 || Math.abs(placed[i]!.y - placed[j]!.y) >= 120).toBe(true);
    for (const p of placed) expect(Math.hypot(p.x - 428, p.y - 340)).toBeLessThan(450); // stays near the centre, no zoom-out needed
  });
});

describe('freeSpot bounds (R05)', () => {
  it('never lands outside the visible area even when the centre is crowded', () => {
    const bounds = { x0: 100, y0: 100, x1: 900, y1: 600 };
    const placed: { x: number; y: number }[] = [];
    for (let i = 0; i < 7; i++) placed.push(freeSpot({ x: 500, y: 350, bounds }, placed));
    for (const p of placed) expect(p.y >= 100 && p.x >= 100 && p.x + 144 <= 900 && p.y + 120 <= 600).toBe(true);
  });
});

describe('palette placement (UI-11)', () => {
  it('anchors near the visible cluster and never falls back under the left rail', () => {
    const bounds = { x0: 116, y0: 80, x1: 900, y1: 600 };
    const nodes = [{ x: 300, y: 220 }, { x: 520, y: 300 }];
    const center = placementCenter(nodes, { x: 500, y: 340, bounds });
    expect(center.x).toBeGreaterThan(400);
    expect(center.y).toBeGreaterThan(240);
    expect(center.x).toBeGreaterThanOrEqual(bounds.x0 + 72);
    expect(center.x).toBeLessThanOrEqual(bounds.x1 - 72);

    const fallback = freeSpot({ x: 400, y: 300, bounds, avoid: [{ x0: 24, y0: 140, x1: 100, y1: 600 }] }, []);
    expect(fallback.x).toBeGreaterThanOrEqual(bounds.x0);
    expect(fallback.x + 144).toBeLessThanOrEqual(bounds.x1);
  });
});

describe('coverInsets (F06)', () => {
  it('tall rail pushes left, wide toolbar/drawer push bottom, docked panel pushes right', () => {
    const canvas = { left: 0, top: 0, right: 1280, bottom: 720 };
    const i = coverInsets(canvas, [
      { left: 24, top: 140, right: 100, bottom: 640 }, // rail
      { left: 16, top: 660, right: 420, bottom: 704 }, // bottom toolbar
      { left: 920, top: 0, right: 1280, bottom: 720 }, // docked inspector
      { left: 2000, top: 0, right: 2100, bottom: 50 }, // off canvas: ignored
      { left: 500, top: 300, right: 800, bottom: 500 }, // floating window mid-canvas: ignored
    ]);
    // a minimap parked against the docked inspector clears the bottom, not a second right band
    const j = coverInsets(canvas, [{ left: 920, top: 0, right: 1280, bottom: 720 }, { left: 760, top: 600, right: 908, bottom: 700 }]);
    expect(j.right).toBe(376);
    expect(j.bottom).toBe(136);
    expect(i.left).toBe(116);
    expect(i.bottom).toBe(76);
    expect(i.right).toBe(376);
    expect(i.top).toBe(16);
  });
});

describe('freeSpot vs cables (RC8 N15)', () => {
  it('never lands on a cable running through the view centre', () => {
    const segments: [{ x: number; y: number }, { x: number; y: number }][] = [[{ x: 0, y: 300 }, { x: 800, y: 300 }]];
    const p = freeSpot({ x: 400, y: 300, segments }, []);
    expect(p.y + 120 < 296 || p.y > 304).toBe(true);
  });
});
