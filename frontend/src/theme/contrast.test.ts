import { describe, expect, it } from 'vitest';
import { THEMES } from './tokens';

const lum = (rgb: number[]) => {
  const [r = 0, g = 0, b = 0] = rgb.map((v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const hex = (h = '#000000') => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const ratio = (a: number[], b: number[]) => {
  const [x = 0, y = 0] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
const ch = (v = '') => v.split(' ').map(Number);

describe.each(['dark', 'light'] as const)('%s earth theme AA contrast', (mode) => {
  const t = THEMES[mode] as Record<string, string>;
  const grounds = [t['--ng-bg-1'], t['--ng-panel'], t['--ng-panel-2']].map(hex);
  it('fg and muted/subtle text pass AA on every ground', () => {
    for (const g of grounds) {
      expect(ratio(hex(t['--ng-fg']), g)).toBeGreaterThanOrEqual(7);
      expect(ratio(hex(t['--ng-fg-muted']), g)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(hex(t['--ng-fg-subtle']), g)).toBeGreaterThanOrEqual(4.5);
    }
  });
  it('accent carries accent-fg on fills and reads as text on panels', () => {
    const acc = ch(t['--ng-accent-rgb']);
    expect(ratio(hex(t['--ng-accent-fg']), acc)).toBeGreaterThanOrEqual(4.5);
    expect(ratio(acc, hex(t['--ng-panel']))).toBeGreaterThanOrEqual(4.5);
  });
});
