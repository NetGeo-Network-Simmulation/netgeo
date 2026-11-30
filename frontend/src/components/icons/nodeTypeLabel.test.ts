import { describe, expect, it } from 'vitest';
import { nodeTypeLabel } from './NetworkDeviceIcon';

describe('nodeTypeLabel (R19-14)', () => {
  it('reads a UPS by its icon, a builtin by its wire kind, a tower as tower', () => {
    expect(nodeTypeLabel({ kind: 'switch' }, { icon: 'ups', builtin: true })).toBe('ups');
    expect(nodeTypeLabel({ kind: 'switch' }, { icon: 'switch', builtin: true })).toBe('switch');
    expect(nodeTypeLabel({ kind: 'switch' })).toBe('switch');
    expect(nodeTypeLabel({ kind: 'ap', intent: { map_role: 'tower' } })).toBe('tower');
  });
});
