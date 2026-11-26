import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

describe('RC14/RC16 minimap frame (N-15)', () => {
  it('uses only a one-pixel theme token border in both themes', () => {
    const css = readFileSync('src/theme/globals.css', 'utf8');
    const rule = css.match(/\.react-flow__minimap\s*\{([^}]*)\}/s)?.[1] ?? '';
    expect(rule).toMatch(/border:\s*1px solid var\(--ng-border\)\s*!important/);
    expect(rule).toMatch(/box-shadow:\s*none\s*!important/);
    expect(rule).toMatch(/outline:\s*none\s*!important/);
    expect(rule).toMatch(/padding:\s*0\s*!important/);
    const mask = css.match(/\.react-flow__minimap-mask\s*\{([^}]*)\}/s)?.[1] ?? '';
    expect(mask).toMatch(/fill:\s*none\s*;/);
    expect(mask).toMatch(/stroke:\s*none\s*;/);
  });
});
