import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

describe('RC14 minimap frame (N-15)', () => {
  it('uses a one-pixel theme token border in both themes', () => {
    const css = readFileSync('src/theme/globals.css', 'utf8');
    expect(css).toMatch(/\.react-flow__minimap\s*\{[^}]*border:\s*1px solid var\(--ng-border\)\s*!important/s);
  });
});
