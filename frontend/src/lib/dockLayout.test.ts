import { beforeEach, describe, expect, it } from 'vitest';
import { clampRect, loadDock, saveDock, pickSpot, resizeRect, snapMove, MIN_W, MIN_H } from './dockLayout';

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
  it('round-trips per panel, including collapsed', () => {
    const s = { mode: 'floating' as const, rect: { x: 5, y: 6, w: 320, h: 240 }, collapsed: true };
    saveDock('inspector', s);
    expect(loadDock('inspector', fb)).toEqual(s);
    expect(loadDock('console', fb)).toEqual(fb);
  });
  it('falls back on corrupt data', () => {
    localStorage.setItem('ng.dock.inspector', '{"mode":"x"}');
    expect(loadDock('inspector', fb)).toEqual(fb);
    localStorage.setItem('ng.dock.inspector', 'not json');
    expect(loadDock('inspector', fb)).toEqual(fb);
  });
});

describe('snapMove', () => {
  it('sticks to viewport edges within the snap distance, not beyond', () => {
    expect(snapMove({ x: 9, y: 11, w: 300, h: 200 }, 1000, 600)).toEqual({ x: 0, y: 0, w: 300, h: 200 });
    expect(snapMove({ x: 691, y: 395, w: 300, h: 200 }, 1000, 600)).toEqual({ x: 700, y: 400, w: 300, h: 200 });
    expect(snapMove({ x: 100, y: 100, w: 300, h: 200 }, 1000, 600)).toMatchObject({ x: 100, y: 100 });
  });
});

describe('resizeRect', () => {
  const r = { x: 100, y: 100, w: 400, h: 300 };
  it('moves only the dragged edges', () => {
    expect(resizeRect(r, 'e', 50, 99, 1000, 800)).toEqual({ x: 100, y: 100, w: 450, h: 300 });
    expect(resizeRect(r, 'nw', -40, -30, 1000, 800)).toEqual({ x: 60, y: 70, w: 440, h: 330 });
  });
  it('holds the opposite edge at the minimum size and stays in the viewport', () => {
    expect(resizeRect(r, 'w', 390, 0, 1000, 800)).toMatchObject({ x: 500 - MIN_W, w: MIN_W });
    expect(resizeRect(r, 'se', 900, 900, 1000, 800)).toMatchObject({ w: 900, h: 700 });
  });
});

describe('pickSpot', () => {
  const area = { w: 1000, h: 700 };
  const box = { w: 148, h: 100 };
  it('takes the first free corner', () => {
    expect(pickSpot([], box, area)).toEqual({ x: 840, y: 588 });
    expect(pickSpot([{ x: 800, y: 500, w: 200, h: 200 }], box, area)).toEqual({ x: 12, y: 588 });
  });
  it('sits beside a docked panel when every corner is covered, never under it', () => {
    const occ = [{ x: 640, y: 0, w: 360, h: 700 }, { x: 16, y: 640, w: 414, h: 42 }, { x: 12, y: 8, w: 373, h: 129 }, { x: 24, y: 192, w: 76, h: 478 }];
    const s = pickSpot(occ, box, area);
    const hit = occ.some((o) => s.x < o.x + o.w && s.x + box.w > o.x && s.y < o.y + o.h && s.y + box.h > o.y);
    expect(hit).toBe(false);
  });
  it('with a docked panel and a covered left side, lands bottom-right of the visible canvas, not beside the toolbar (R03)', () => {
    const occ = [{ x: 640, y: 0, w: 360, h: 700 }, { x: 16, y: 640, w: 414, h: 42 }, { x: 12, y: 8, w: 373, h: 129 }];
    expect(pickSpot(occ, box, area)).toEqual({ x: 640 - 148 - 12, y: 588 });
  });
  it('keeps the current spot while it is still free', () => {
    expect(pickSpot([], box, area, 12, { x: 12, y: 12 })).toEqual({ x: 12, y: 12 });
  });
});
