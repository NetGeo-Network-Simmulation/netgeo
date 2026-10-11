import { describe, expect, it } from 'vitest';
import { emulUnavailable, isEmulatedRouterNos } from './emulNos';

describe('emulNos', () => {
  it('recognises emulated router NOS only', () => {
    expect(['frr', 'bird', 'vyos', 'srl'].every(isEmulatedRouterNos)).toBe(true);
    expect(['ovs', 'ios', undefined].some((n) => isEmulatedRouterNos(n))).toBe(false);
  });
  it('gates console/capture like the backend', () => {
    expect(emulUnavailable('ovs', 'console')).toMatch(/ovs/);
    expect(emulUnavailable('ovs', 'capture')).toMatch(/ovs/);
    expect(emulUnavailable('bird', 'capture')).toMatch(/FRR-only/);
    expect(emulUnavailable('bird', 'console')).toBeNull();
    expect(emulUnavailable('frr', 'capture')).toBeNull();
  });
});
