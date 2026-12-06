import { describe, expect, it } from 'vitest';
import { deviceByKey, deviceMatches } from './deviceCatalog';

describe('deviceMatches (T-16)', () => {
  it('finds the Host / PC template by the alias "windows"', () => {
    expect(deviceMatches(deviceByKey.host!, 'windows')).toBe(true);
    expect(deviceMatches(deviceByKey['core-router']!, 'windows')).toBe(false);
  });
  it('matches multi-word labels', () => {
    expect(deviceMatches(deviceByKey['core-router']!, 'Core Router')).toBe(true);
  });
});
