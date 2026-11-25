import { describe, expect, it } from 'vitest';
import { deviceNameParts } from './DeviceName';
import { nextDefaultDeviceName } from '@/lib/placeDevice';

describe('distinguishable default device names (UI-12)', () => {
  it('numbers duplicate defaults and keeps the suffix when the model is truncated', () => {
    const base = 'C8235-E-G2SecureRouter';
    const second = nextDefaultDeviceName([{ name: `${base}-1` }], base);
    expect(second).toBe(`${base}-2`);
    const a = deviceNameParts(`${base}-1`);
    const b = deviceNameParts(`${base}-2`);
    expect(a.stem).toBe(b.stem);
    expect(a.suffix).toBe('-1');
    expect(b.suffix).toBe('-2');
    expect(a.suffix).not.toBe(b.suffix);
  });
});
