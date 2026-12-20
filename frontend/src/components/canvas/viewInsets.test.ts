import { describe, expect, it } from 'vitest';
import { clearInspector, coverInsets, FIT_MIN_ZOOM, fitViewport } from './viewInsets';

const canvas = { left: 0, top: 56, right: 1440, bottom: 880 };
const box = (left: number, top: number, w: number, h: number) => ({ left, top, right: left + w, bottom: top + h });

describe('coverInsets', () => {
  it('clears the top-left toolbar cluster on top and a bottom-right minimap on the bottom', () => {
    const i = coverInsets(canvas, [box(12, 69, 372, 70), box(1280, 760, 148, 100), box(24, 240, 76, 500)]);
    expect(i.top).toBeGreaterThanOrEqual(139 - 56 + 16);
    expect(i.bottom).toBeGreaterThanOrEqual(880 - 760 + 16);
    expect(i.left).toBeGreaterThanOrEqual(100 + 16); // rail
  });
  it('a docked panel eats the right edge only', () => {
    const i = coverInsets(canvas, [box(1080, 56, 360, 824)]);
    expect(i.right).toBe(360 + 16);
    expect(i.top).toBe(16);
  });
});

describe('coverInsets tall columns (RC9 N13)', () => {
  it('a zoom-control column beside a docked panel clears sideways, not by pushing the whole top down', () => {
    const c = { left: 0, top: 56, right: 768, bottom: 447 };
    const i = coverInsets(c, [box(477, 56, 268, 391), box(436, 100, 26, 130)]);
    expect(i.right).toBeGreaterThanOrEqual(768 - 436 + 16);
    expect(i.top).toBeLessThan(100);
  });
});

describe('fitViewport', () => {
  const none = { top: 0, right: 0, bottom: 0, left: 0 };
  it('centres a graph that fits', () => {
    expect(fitViewport({ x: 0, y: 0, width: 100, height: 100 }, { width: 400, height: 300 }, none, 0.8)).toEqual({ zoom: 1, x: 150, y: 100 });
  });
  it('holds the readable floor and keeps the top-left in view instead of shrinking', () => {
    const v = fitViewport({ x: 100, y: 100, width: 1000, height: 1000 }, { width: 800, height: 400 }, { top: 50, right: 0, bottom: 50, left: 100 }, 0.8);
    expect(v.zoom).toBe(0.8);
    expect(v.x + 100 * v.zoom).toBe(100); // bounds' left edge on the left inset
    expect(v.y + 100 * v.zoom).toBe(50); // bounds' top edge on the top inset
  });
  it('fits below the old 0.35 floor when the dock leaves only a narrow but usable strip (N-10)', () => {
    const i = coverInsets({ left: 0, top: 0, right: 980, bottom: 340 }, [box(696, 12, 284, 328), box(116, 288, 420, 52)]);
    const v = fitViewport({ x: 0, y: 0, width: 800, height: 800 }, { width: 980, height: 340 }, i, FIT_MIN_ZOOM);
    expect(v.zoom).toBeLessThan(0.35);
    expect(v.x).toBeGreaterThanOrEqual(i.left - 0.01);
    expect(v.y).toBeGreaterThanOrEqual(i.top - 0.01);
    expect(v.x + 800 * v.zoom).toBeLessThanOrEqual(980 - i.right + 0.01);
    expect(v.y + 800 * v.zoom).toBeLessThanOrEqual(340 - i.bottom + 0.01);
  });
});

describe('clearInspector', () => {
  const none = { left: 100, right: 0 };
  it('moves the graph just clear of the Inspector, and only when there is room', () => {
    expect(clearInspector({ x: 500, zoom: 1 }, { x: 0, width: 600 }, 1400, none).x).toBe(416); // right edge 1100 -> 1016
    expect(clearInspector({ x: 300, zoom: 1 }, { x: 0, width: 600 }, 1400, none).x).toBe(300); // already clear
    expect(clearInspector({ x: 150, zoom: 1 }, { x: 0, width: 1100 }, 1400, none).x).toBe(150); // too wide: stays centred
    expect(clearInspector({ x: 500, zoom: 1 }, { x: 0, width: 600 }, 1400, { left: 100, right: 390 }).x).toBe(500); // panel already open
  });
});
