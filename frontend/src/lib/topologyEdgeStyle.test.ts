import { describe, expect, it } from 'vitest';
import { edgeStroke, topologyEdgeVisual } from './topologyEdgeStyle';

describe('topologyEdgeVisual', () => {
  it.each([
    ['cat6a', 'Copper', undefined],
    ['mmf_om4', 'Fiber', undefined],
    ['dac', 'DAC', '10 3'],
    ['aoc', 'AOC', '10 3 2 3'],
    ['coax', 'Coax', '1 3'],
    ['serial', 'Serial', undefined],
  ])('maps %s media to its visual language', (media, label, dash) => {
    const visual = topologyEdgeVisual({ media, linkType: 'copper', status: 'up' });
    expect(visual.label).toBe(label);
    expect(visual.strokeDasharray).toBe(dash);
    expect(visual.statusFill).toBe('var(--ng-success)');
  });

  it('renders an unplanned logical link thin and translucent', () => {
    expect(topologyEdgeVisual({ linkType: 'fiber' })).toMatchObject({
      label: 'Not yet planned',
      strokeWidth: 1,
      opacity: 0.38,
    });
  });

  it('keeps straight cable solid until optional wiring says otherwise', () => {
    expect(topologyEdgeVisual({ media: 'cat6', linkType: 'copper' }).strokeDasharray).toBeUndefined();
    expect(topologyEdgeVisual({ media: 'cat6', linkType: 'copper', wiring: 'crossover' }).strokeDasharray).toBe('7 4');
    expect(topologyEdgeVisual({ media: 'cat6', linkType: 'copper', wiring: 'rollover' }).strokeDasharray).toBe('2 3');
  });

  it('distinguishes cable types by pattern, never by hue', () => {
    const v = (media: string | null, linkType: 'copper' | 'wireless' | 'virtual') =>
      topologyEdgeVisual({ media, linkType });
    const copper = v('cat6a', 'copper');
    expect([copper.strokeDasharray, copper.rails, copper.zigzag]).toEqual([undefined, undefined, undefined]);
    expect(v('smf_os2', 'copper').rails).toBe(true);
    expect(v(null, 'wireless').strokeDasharray).toBe('2 6');
    expect(v('serial', 'copper').zigzag).toBe(true);
    for (const [m, t] of [['cat6a', 'copper'], ['smf_os2', 'copper'], ['dac', 'copper'], ['aoc', 'copper'], ['coax', 'copper'], ['serial', 'copper'], [null, 'wireless'], [null, 'virtual']] as const) {
      expect(v(m, t).stroke).toBe('var(--ng-fg-muted)');
    }
  });

  it('uses the accent only when selected', () => {
    const visual = topologyEdgeVisual({ media: 'cat6', linkType: 'copper' });
    expect(edgeStroke(visual, true)).toBe('var(--ng-primary)');
    expect(edgeStroke(visual, false)).toBe('var(--ng-fg-muted)');
  });
});
