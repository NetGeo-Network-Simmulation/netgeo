import { describe, expect, it } from 'vitest';
import { packLabel, packMatches } from './placeDevice';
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
