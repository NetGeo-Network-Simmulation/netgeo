import { describe, expect, it } from 'vitest';
import { panCameraByPixels, zoomCameraAtCursor, type RackCameraPose } from './rackCamera';

const projected = (pose: RackCameraPose, x: number, y: number, elevation: number, aspect: number) => {
  const dx = x - pose.cx;
  return {
    x: dx * Math.cos(pose.az) / (pose.span * aspect),
    y: (-dx * Math.sin(pose.az) * Math.sin(elevation) + (y - pose.cy) * Math.cos(elevation)) / pose.span,
  };
};

describe('rack camera controls', () => {
  it('anchors wheel zoom at the cursor and pans the view with the pointer', () => {
    const pose = { az: 7 * Math.PI / 180, span: 1.2, cx: 0.2, cy: 0.9 };
    const elevation = 4 * Math.PI / 180;
    const cursor = { x: 0.35, y: -0.45 };
    const before = projected(pose, cursor.x, cursor.y, elevation, 1.5);
    const zoomed = zoomCameraAtCursor(pose, before, 0.8, 1.5, elevation);
    const after = projected(zoomed, cursor.x, cursor.y, elevation, 1.5);

    expect(zoomed.span).toBeCloseTo(0.96);
    expect(after.x).toBeCloseTo(before.x);
    expect(after.y).toBeCloseTo(before.y);

    const panned = panCameraByPixels(zoomed, 20, -10, 1000, 700, 1.5, elevation);
    expect(panned.cx).toBeLessThan(zoomed.cx);
    expect(panned.cy).toBeLessThan(zoomed.cy);
  });
});
