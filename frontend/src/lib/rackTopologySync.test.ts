import { describe, expect, it } from 'vitest';
import type { NodeModel } from '@/api/types';
import { layoutRackInstalledNode } from './rackTopologySync';

const node = (id: string, kind: NodeModel['kind']): NodeModel => ({
  id, project_id: 'p1', name: id, kind, nos: 'frr', mode: 'sim', x: 999, y: 999,
  interfaces: [], config_ref: null, status: 'stopped',
});

describe('layoutRackInstalledNode', () => {
  it('adds a rack-first node and gives the whole snapshot deterministic hierarchy positions', () => {
    const first = layoutRackInstalledNode([node('cloud', 'cloud')], [], node('switch', 'switch'));
    const second = layoutRackInstalledNode([node('cloud', 'cloud')], [], node('switch', 'switch'));

    expect(first).toEqual(second);
    expect(first.map(({ id }) => id)).toEqual(['cloud', 'switch']);
    expect(first.every(({ x, y }) => x !== 999 && y !== 999)).toBe(true);
  });
});
