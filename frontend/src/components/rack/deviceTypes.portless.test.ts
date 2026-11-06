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
