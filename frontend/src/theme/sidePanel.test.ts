import { describe, expect, it } from 'vitest';

const sources = import.meta.glob('../components/**/*.tsx', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;

describe('sidebars', () => {
  it('use SIDE_PANEL from theme/shell, not a slab glued to the window edge', () => {
    const glued = Object.entries(sources).filter(([, src]) => /absolute (right|left)-0 top-0[^"'`]*["'`]?[^"`]{0,40}\bh-full\b/.test(src)).map(([path]) => path);
    expect(glued).toEqual([]);
  });
});
