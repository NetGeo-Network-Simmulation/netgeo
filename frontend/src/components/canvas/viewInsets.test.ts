import { describe, expect, it } from 'vitest';
import { coverInsets, fitViewport } from './viewInsets';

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
});
