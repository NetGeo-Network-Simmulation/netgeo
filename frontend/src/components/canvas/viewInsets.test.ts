import { describe, expect, it } from 'vitest';
import { coverInsets } from './viewInsets';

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
