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
      expect(ratio(hex(t['--ng-fg-muted']), g)).toBeGreaterThanOrEqual(mode === 'dark' ? 7 : 4.5);
      expect(ratio(hex(t['--ng-fg-subtle']), g)).toBeGreaterThanOrEqual(4.5);
    }
  });
  it('accent carries accent-fg on fills and reads as text on panels', () => {
    const acc = ch(t['--ng-accent-rgb']);
    expect(ratio(hex(t['--ng-accent-fg']), acc)).toBeGreaterThanOrEqual(4.5);
    expect(ratio(acc, hex(t['--ng-panel']))).toBeGreaterThanOrEqual(4.5);
  });
  it('informational ledger text and 55%-fg control outlines meet AA / 3:1 (UI-08)', () => {
    for (const g of grounds) expect(ratio(hex(t['--ng-info']), g)).toBeGreaterThanOrEqual(4.5);
    const fg = ch(t['--ng-fg-rgb']);
    for (const bgHex of [t['--ng-bg-1'], t['--ng-panel'], t['--ng-panel-2']]) {
      const bg = hex(bgHex);
      const border = fg.map((v, i) => Math.round(v * 0.55 + (bg[i] ?? 0) * 0.45));
      expect(ratio(border, bg)).toBeGreaterThanOrEqual(3);
    }
  });
});

describe('dark theme is calm, not glaring', () => {
  const t = THEMES.dark as Record<string, string>;
  it('fg is 13-15:1 on the app ground and never above 15 on any ground', () => {
    const r = ratio(hex(t['--ng-fg']), hex(t['--ng-bg-1']));
    expect(r).toBeGreaterThanOrEqual(13);
    expect(r).toBeLessThanOrEqual(15);
    for (const k of ['--ng-bg-0', '--ng-panel', '--ng-panel-2']) expect(ratio(hex(t[k]), hex(t['--ng-fg']))).toBeLessThanOrEqual(15);
  });
  it('ground is neutral-warm (r>=g>=b, small chroma) and surfaces step lighter', () => {
    for (const k of ['--ng-bg-1', '--ng-panel', '--ng-panel-2']) {
      const [r = 0, g = 0, b = 0] = hex(t[k]);
      expect(r).toBeGreaterThanOrEqual(g); expect(g).toBeGreaterThanOrEqual(b); expect(r - b).toBeLessThanOrEqual(8);
    }
    expect(lum(hex(t['--ng-bg-1']))).toBeLessThan(lum(hex(t['--ng-panel'])));
    expect(lum(hex(t['--ng-panel']))).toBeLessThan(lum(hex(t['--ng-panel-2'])));
  });
});

describe.each(['dark', 'light'] as const)('%s 2.5D icon tones', (mode) => {
  const t = THEMES[mode] as Record<string, string>;
  it('body holds 3:1 against every ground and 4.5:1 under glyphs', () => {
    for (const k of ['--ng-bg-0', '--ng-bg-1', '--ng-panel', '--ng-panel-2']) expect(ratio(hex(t['--ng-icon-front']), hex(t[k]))).toBeGreaterThanOrEqual(3);
    expect(ratio(hex(t['--ng-icon-glyph']), hex(t['--ng-icon-front']))).toBeGreaterThanOrEqual(4.5);
  });
  it('top face is lighter and side face darker than the body', () => {
    expect(lum(hex(t['--ng-icon-top']))).toBeGreaterThan(lum(hex(t['--ng-icon-front'])));
    expect(lum(hex(t['--ng-icon-side']))).toBeLessThan(lum(hex(t['--ng-icon-front'])));
  });
});
