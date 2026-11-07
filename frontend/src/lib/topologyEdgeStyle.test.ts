import { describe, expect, it } from 'vitest';
import { topologyEdgeVisual } from './topologyEdgeStyle';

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
});
