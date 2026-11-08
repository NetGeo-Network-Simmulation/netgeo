import { beforeEach, describe, expect, it } from 'vitest';
import { clampRect, loadDock, saveDock, MIN_W, MIN_H } from './dockLayout';

const fb = { mode: 'docked' as const, rect: { x: 1, y: 2, w: 300, h: 200 } };

describe('clampRect', () => {
  it('keeps window inside viewport', () => {
    expect(clampRect({ x: -50, y: 900, w: 400, h: 300 }, 1000, 600)).toEqual({ x: 0, y: 300, w: 400, h: 300 });
    expect(clampRect({ x: 900, y: 0, w: 400, h: 300 }, 1000, 600).x).toBe(600);
  });
  it('enforces min and max size', () => {
    const r = clampRect({ x: 0, y: 0, w: 10, h: 10 }, 1000, 600);
    expect([r.w, r.h]).toEqual([MIN_W, MIN_H]);
    expect(clampRect({ x: 0, y: 0, w: 5000, h: 5000 }, 1000, 600)).toMatchObject({ w: 1000, h: 600 });
  });
});

describe('persistence', () => {
  beforeEach(() => localStorage.clear());
  it('round-trips per panel and per user', () => {
    const s = { mode: 'floating' as const, rect: { x: 5, y: 6, w: 320, h: 240 } };
    saveDock('inspector', 'ana', s);
    expect(loadDock('inspector', 'ana', fb)).toEqual(s);
    expect(loadDock('inspector', 'bob', fb)).toEqual(fb);
    expect(loadDock('console', 'ana', fb)).toEqual(fb);
  });
  it('falls back on corrupt data', () => {
    localStorage.setItem('ng.dock.ana.inspector', '{"mode":"x"}');
    expect(loadDock('inspector', 'ana', fb)).toEqual(fb);
    localStorage.setItem('ng.dock.ana.inspector', 'not json');
    expect(loadDock('inspector', 'ana', fb)).toEqual(fb);
  });
});
