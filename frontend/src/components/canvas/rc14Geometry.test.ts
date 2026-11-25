import { describe, expect, it } from 'vitest';
import { LedPanel } from '@/lib/three/ledPanel';
import { linkGeometry } from './floatingEdge';

describe('RC14 topology geometry guards (N-04)', () => {
  it('keeps coincident edge geometry finite and uploads LED rows as one correctly sized texture', () => {
    const box = { cx: 120, cy: 80, hw: 28, hh: 24, round: true };
    const g = linkGeometry(box, box);
    expect([g.sx, g.sy, g.tx, g.ty, g.mid.x, g.mid.y, g.su.x, g.su.y, g.tu.x, g.tu.y].every(Number.isFinite)).toBe(true);
    expect(g.path).not.toMatch(/NaN|Infinity/);

    const panel = new LedPanel(18);
    panel.markRows(3, 16);
    expect(panel.texture.updateRanges).toHaveLength(0);
  });
});
