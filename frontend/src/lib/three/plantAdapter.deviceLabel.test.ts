import { expect, it } from 'vitest';
import { deviceLabel } from './plantAdapter';

it('does not repeat the vendor already in the model name (F5)', () => {
  expect(deviceLabel('MikroTik', 'MikroTik CCR2116-12G-4S+')).toBe('MikroTik CCR2116-12G-4S+');
  expect(deviceLabel('Cisco', 'Catalyst 9300')).toBe('Cisco Catalyst 9300');
});
