import { describe, expect, it } from 'vitest';
import { networkIconKind, vendorBadge } from './NetworkDeviceIcon';

describe('network icon map', () => {
  it.each([
    ['switch', 'Campus L3 core', 'switch-l3'],
    ['switch', 'Access 48P', 'switch-l2'],
    ['cpe', 'Fiber ONU', 'onu'],
    ['cpe', 'Outdoor subscriber radio', 'ptp-radio'],
    ['ap', 'Office access point', 'ap'],
    ['host', 'Field laptop', 'laptop'],
    ['host', 'Operator desktop', 'desktop'],
  ] as const)('maps %s / %s to %s', (kind, name, expected) => {
    expect(networkIconKind({ kind, name, device_type_id: null })).toBe(expected);
  });

  it('uses short vendor text, never a logo asset', () => {
    expect(vendorBadge({ name: 'Example router', device_type_id: 'juniper:mx204' })).toBe('JUNI');
  });
});
