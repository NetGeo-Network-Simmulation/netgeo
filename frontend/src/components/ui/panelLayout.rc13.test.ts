import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearOfOverlays } from './FloatingWindow';
import { effectiveDockMode, plantToolbarLayout, drawerMaxHeight } from '@/lib/dockLayout';
import { drawerMax } from '@/store/uiStore';

const box = (left: number, top: number, width: number, height: number) => {
  const el = document.createElement('div');
  el.getBoundingClientRect = () => ({
    left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON() {},
  }) as DOMRect;
  return el;
};

const hits = (a: { x: number; y: number; w: number; h: number }, b: { left: number; top: number; width: number; height: number }) =>
  a.x < b.left + b.width && a.x + a.w > b.left && a.y < b.top + b.height && a.y + a.h > b.top;

afterEach(() => vi.unstubAllGlobals());

describe('RC13 panel layout rule', () => {
  it('moves a floating drawer clear of the topology toolbar and another floating panel (UI-04)', () => {
    vi.stubGlobal('innerWidth', 1440);
    vi.stubGlobal('innerHeight', 900);
    const toolbar = box(16, 810, 405, 40);
    const inspector = box(1068, 72, 360, 700);
    const rect = { x: 331, y: 570, w: 820, h: 276 };
    const out = clearOfOverlays(rect, [toolbar, inspector]);
    const toolbarRect = toolbar.getBoundingClientRect();
    const inspectorRect = inspector.getBoundingClientRect();
    expect(hits(out, toolbarRect)).toBe(false);
    expect(hits(out, inspectorRect)).toBe(false);
  });

  it('keeps a 980x700 Inspector + drawer layout docked with a usable canvas band (UI-10)', () => {
    expect(effectiveDockMode('floating', 980)).toBe('docked');
    const drawer = drawerMaxHeight(700, 980);
    expect(drawer).toBe(276);
    expect(drawerMax(700, 980)).toBe(drawer);
    const workspace = 700 - 56 - 28;
    expect(workspace - drawer).toBeGreaterThanOrEqual(workspace * 0.5);
  });

  it('keeps the Plant toolbar clear of the rack column at 980px (N-09)', () => {
    const layout = plantToolbarLayout(980);
    expect(layout).toEqual({ left: 96, width: 236 });
    expect(layout.left + layout.width).toBeLessThanOrEqual(340);
  });
});
