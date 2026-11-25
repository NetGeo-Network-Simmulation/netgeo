import { describe, expect, it } from 'vitest';
import { linkGeometry, linkSamples } from './floatingEdge';
import { overlapArea, placeBeside } from './labelPlacement';

describe('link label cable avoidance (UI-03)', () => {
  it('samples a curved cable path and finds a label spot clear of it', () => {
    const cable = linkGeometry(
      { cx: 0, cy: 0, hw: 20, hh: 20, round: true },
      { cx: 240, cy: 0, hw: 20, hh: 20, round: true },
      40,
    );
    expect(cable.control).not.toBeNull();
    const samples = linkSamples(cable);
    const onCurve = samples.reduce((best, p) => (Math.abs(p.x - 120) < Math.abs(best.x - 120) ? p : best));
    expect(onCurve.y).toBeGreaterThan(20); // this spot is not on the straight chord at y=0

    const cableBoxes = samples.map((p) => ({ x: p.x - 2, y: p.y - 2, w: 4, h: 4 }));
    const label = placeBeside(
      { x: cable.sx, y: cable.sy },
      cable.su,
      64,
      13,
      cableBoxes,
      { steps: [6, 14, 24, 36, 50, 66, 84, 104, 130], gap: 4, anchor: 'end', maxAlong: cable.len / 2 },
    );
    expect(label.clear).toBe(true);
    expect(cableBoxes.every((box) => overlapArea(label, box) === 0)).toBe(true);
  });
});
