import { describe, expect, it } from 'vitest';
import type { DeviceType } from '@/api/client';
import { productOptionsFor } from './productOptions';

const t = (id: string, icon: string): DeviceType => ({ id, name: id, category: 'x', icon, description: '', builtin: false });

describe('productOptionsFor (T-31)', () => {
  const all = [t('r2', 'router'), t('r1', 'router'), t('s1', 'switch'), t('fw', 'firewall')];
  it('lists only models of the node kind, sorted by name', () => {
    expect(productOptionsFor('router', all, '').map((o) => o.value)).toEqual(['r1', 'r2']);
  });
  it('keeps an already-assigned model of another kind', () => {
    expect(productOptionsFor('router', all, 'fw').map((o) => o.value)).toEqual(['fw', 'r1', 'r2']);
  });
  it('falls back to everything when the catalog has no model of that kind', () => {
    expect(productOptionsFor('ap', all, '')).toHaveLength(4);
  });
});
