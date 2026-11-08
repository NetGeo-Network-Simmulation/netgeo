import { describe, expect, it, vi } from 'vitest';
import { packLabel, packMatches, placePackDevice } from './placeDevice';
import { nodesApi } from '@/api/client';
import type { DeviceType } from '@/api/client';

const c9300 = { id: 'cisco:cisco-c9300-48p', name: 'Cisco Catalyst 9300-48P', vendor: 'Cisco', sku: 'C9300-48P-E' } as DeviceType;

describe('packMatches', () => {
  it.each(['Cisco', '9300', 'c9300-48p-e', 'catalyst'])('finds C9300 by %s', (q) => expect(packMatches(c9300, q)).toBe(true));
  it('rejects empty and unrelated queries', () => {
    expect(packMatches(c9300, '  ')).toBe(false);
    expect(packMatches(c9300, 'mikrotik')).toBe(false);
  });
});

describe('packLabel', () => {
  it('drops vendor, brackets and spaces so the hostname is console-safe', () => {
    expect(packLabel({ name: 'Cisco Catalyst 9300-48P (IOS-XE)', vendor: 'Cisco' } as DeviceType)).toBe('Catalyst 9300-48P');
    expect(packLabel({ name: 'MikroTik CCR2116-12G-4S+', vendor: 'MikroTik' } as DeviceType)).toBe('CCR2116-12G-4S+');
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
