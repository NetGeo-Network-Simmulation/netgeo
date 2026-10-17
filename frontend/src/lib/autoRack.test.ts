import { describe, expect, it } from 'vitest';
import type { DeviceType, RackPowerReport } from '@/api/client';
import type { NodeModel, Rack } from '@/api/types';
import { buildAutoRackPreview } from './autoRack';

const node = (id: string, kind: NodeModel['kind'], type: string): NodeModel => ({
  id, project_id: 'p1', name: id, kind, nos: 'frr', mode: 'sim', x: 0, y: 0,
  interfaces: [], config_ref: null, status: 'stopped', device_type_id: type,
});
const racks: Rack[] = [
  { id: 'r-b', project_id: 'p1', site_id: null, name: 'Rack B', ru_height: 6 },
  { id: 'r-a', project_id: 'p1', site_id: null, name: 'Rack A', ru_height: 6 },
];
const types: DeviceType[] = [
  { id: 'switch', name: 'Switch', category: 'switch', description: '', builtin: true, power_watts_max: 100, physical: { ru: 1, form_factor: 'rackmount' } },
  { id: 'server', name: 'Server', category: 'server', description: '', builtin: true, power_watts_max: 500, physical: { ru: 2, form_factor: 'rackmount' } },
];
const report = (rack_id: string, max_w: number): RackPowerReport => ({
  rack_id, rack: rack_id, node_count: 0,
  totals: { typical_w: max_w, max_w, typical_btu_h: 0, max_btu_h: 0, psu_capacity_w: 0 },
  redundancy: { redundant: 0, 'non-redundant': 0, insufficient: 0, unknown: 0, unmodeled: 0 },
  nodes: [], unknown: [], unknown_count: 0,
});

describe('buildAutoRackPreview', () => {
  it('is deterministic and balances max-power/heat while placing server roles low and network roles high', () => {
    const nodes = [node('sw1', 'switch', 'switch'), node('srv1', 'server', 'server')];
    const reports = [report('r-a', 0), report('r-b', 400)];
    const first = buildAutoRackPreview(nodes, racks, types, reports);
    const second = buildAutoRackPreview(nodes, racks, types, reports);

    expect(first).toEqual(second);
    expect(first.placements.find((item) => item.nodeId === 'srv1')).toMatchObject({ rackId: 'r-a', ruStart: 1, ruSpan: 2 });
    expect(first.placements.find((item) => item.nodeId === 'sw1')).toMatchObject({ ruStart: 6, ruSpan: 1 });
    expect(first.racks.find((item) => item.rackId === 'r-a')?.projectedBtuH).toBe(2047);
  });
});
