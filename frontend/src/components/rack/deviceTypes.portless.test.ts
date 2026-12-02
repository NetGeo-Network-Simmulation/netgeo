import { describe, expect, it } from 'vitest';
import { resolveDeviceType } from './deviceTypes';
import type { DeviceType as CatalogEntry } from '@/api/client';

describe('resolveDeviceType portless pack device', () => {
  it('builds a UPS from its pack entry instead of the generic OLT fallback (F1)', () => {
    const ups = { id: 'power:eaton-9px3000rt', name: 'Eaton 9PX 3000', vendor: 'Eaton', physical: { ru: 2 } } as CatalogEntry;
    const dt = resolveDeviceType('forgeos', 'server', [], ups);
    expect(dt.slug).toBe('power:eaton-9px3000rt');
    expect(dt.uHeight).toBe(2);
    expect(dt.brand.label).toBe('Eaton');
  });
});

describe('resolveDeviceType for a palette node without a device type (RC22 F-09)', () => {
  const iface = (i: number, type: string) => ({ id: `i${i}`, node_id: 'n', name: `Ethernet${i + 1}`, type, ip: [], speed: 1000, mtu: 1500 });
  const seeded = [...Array(8)].map((_, i) => iface(i, 'eth'))
    .concat([...Array(4)].map((_, i) => iface(8 + i, 'sfp')), [...Array(2)].map((_, i) => iface(12 + i, 'qsfp')));
  it('a seeded EOS switch (8x1G + 4xSFP+ + 2xQSFP28) is the generic chassis, not a 32-port curated spine', () => {
    const dt = resolveDeviceType('eos', 'switch', seeded as never);
    expect(dt.slug).toBe('generic-switch');
    expect(dt.model).not.toMatch(/7050/);
  });
  it('a node whose ports match a curated seed still resolves to that seed', () => {
    expect(resolveDeviceType('eos', 'switch', []).slug).not.toBe('generic-switch');
  });
});
