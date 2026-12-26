import { describe, expect, it } from 'vitest';
import { signalColors } from '@/store/mapStore';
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

describe('high-contrast theme', () => {
  const t = THEMES['high-contrast'] as Record<string, string>;
  const grounds = ['--ng-bg-0', '--ng-bg-1', '--ng-panel', '--ng-panel-2'].map((k) => hex(t[k]));
  const mix = (top: number[], a: number, bg: number[]) => top.map((v, i) => Math.round(v * a + (bg[i] ?? 0) * (1 - a)));

  it('has every token the other themes have, so switching leaves nothing behind', () => {
    for (const other of [THEMES.dark, THEMES.light]) expect(Object.keys(t).sort()).toEqual(Object.keys(other).sort());
  });
  it('body text is AAA and every other text colour at least AA', () => {
    for (const g of grounds) {
      for (const k of ['--ng-fg', '--ng-fg-muted', '--ng-fg-subtle']) expect(ratio(hex(t[k]), g)).toBeGreaterThanOrEqual(7);
      // 0.66 is the lowest `text-fg/NN` step (tailwind.config.js `readable`).
      expect(ratio(mix(ch(t['--ng-fg-rgb']), 0.66, g), g)).toBeGreaterThanOrEqual(7);
      for (const k of ['--ng-success', '--ng-warning', '--ng-danger', '--ng-info', '--ng-unknown', '--ng-primary', '--ng-secondary']) {
        expect(ratio(hex(t[k]), g)).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(ratio(hex(t['--ng-accent-fg']), ch(t['--ng-accent-rgb']))).toBeGreaterThanOrEqual(7);
  });
  it('control outlines and the focus ring are at least 3:1', () => {
    for (const g of grounds) {
      expect(ratio(mix(ch(t['--ng-fg-rgb']), 0.55, g), g)).toBeGreaterThanOrEqual(3);
      expect(ratio(mix([255, 255, 255], 0.5, g), g)).toBeGreaterThanOrEqual(3); // --ng-border
      expect(ratio(hex(t['--ng-primary']), g)).toBeGreaterThanOrEqual(3);
    }
  });
  it('status channels match the status colours', () => {
    for (const k of ['success', 'warning', 'danger', 'info']) expect(ch(t[`--ng-${k}-rgb`])).toEqual(hex(t[`--ng-${k}`]));
  });

  // Machado, Oliveira & Fernandes 2009, severity 1.0, applied to linear RGB.
  const CVD: Record<string, number[][]> = {
    none: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    protanopia: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    deuteranopia: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
    tritanopia: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
  };
  const lab = (rgb: number[], m: number[][]) => {
    const v = rgb.map((x) => { const c = x / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
    const [r = 0, g = 0, b = 0] = m.map((row) => Math.min(1, Math.max(0, row.reduce((sum, k, i) => sum + k * (v[i] ?? 0), 0))));
    const f = (x: number) => (x > 0.008856 ? Math.cbrt(x) : 7.787 * x + 16 / 116);
    const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047);
    const y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
    const z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
    return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
  };
  it.each(Object.keys(CVD))('the four signal strengths on the map stay apart under %s', (kind) => {
    document.documentElement.classList.add('hc');
    const colors = signalColors().map((c) => lab(hex(c), CVD[kind]!));
    document.documentElement.classList.remove('hc');
    for (let i = 0; i < 4; i++) for (let j = i + 1; j < 4; j++) expect(Math.hypot(...colors[i]!.map((v, n) => v - (colors[j]![n] ?? 0)))).toBeGreaterThanOrEqual(20);
    expect(signalColors()[0]).toBe('#FF453A'); // the other themes keep theirs
  });
  it.each(Object.keys(CVD))('up/down/warning/unknown stay apart under %s (CIE76 >= 20)', (kind) => {
    const colors = ['--ng-success', '--ng-danger', '--ng-warning', '--ng-unknown'].map((k) => lab(hex(t[k]), CVD[kind]!));
    for (let i = 0; i < colors.length; i++) {
      for (let j = i + 1; j < colors.length; j++) {
        expect(Math.hypot(...colors[i]!.map((v, n) => v - (colors[j]![n] ?? 0)))).toBeGreaterThanOrEqual(20);
      }
    }
  });
});
