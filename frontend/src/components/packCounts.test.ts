import { expect, it } from 'vitest';
import { packCounts } from './SettingsPanel';

it('shows parts-only packs by their part count (RC8 M20)', () => {
  expect(packCounts({ device_count: 0, module_count: 247 })).toBe('Parts only · 247 parts');
  expect(packCounts({ device_count: 1, module_count: 0 })).toBe('1 device');
  expect(packCounts({ device_count: 18, module_count: 5 })).toBe('18 devices');
});
