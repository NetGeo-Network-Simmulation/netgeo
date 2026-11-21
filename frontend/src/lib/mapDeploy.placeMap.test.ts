import { describe, expect, it, vi } from 'vitest';
import { nodesApi } from '@/api/client';
import { useTopologyStore } from '@/store/topologyStore';
import { placeMapDevice } from './mapDeploy';

describe('placeMapDevice (RC7 M01)', () => {
  it('persists a tower as a geo-placed ap node with map_role=tower, and the RF endpoint filter sees it', async () => {
    const create = vi.spyOn(nodesApi, 'create').mockImplementation(async (b) => ({ id: 'n1', ...b }) as never);
    const node = await placeMapDevice('p1', 'tower', -2.99, 104.75);
    expect(create.mock.calls[0]![0]).toMatchObject({
      project_id: 'p1', name: 'TWR-1', kind: 'ap', lat: -2.99, lon: 104.75, intent: { map_role: 'tower' },
    });
    expect(useTopologyStore.getState().nodes.get(node.id)).toBeTruthy();
    expect(useTopologyStore.getState().nodeList().filter((n) => n.kind === 'ap' && n.lat != null)).toHaveLength(1);
  });
});
