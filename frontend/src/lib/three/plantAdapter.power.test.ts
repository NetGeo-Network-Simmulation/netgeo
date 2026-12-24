import { describe, expect, it } from 'vitest';
import type { NodeModel, PowerFeed, Rack, Topology } from '@/api/types';
import type { DeviceType as CatalogEntry, ModuleType } from '@/api/client';
import { adaptTopology, effectiveRackPowerDomain } from './plantAdapter';

const rack: Rack = {
  id: 'r1', project_id: 'p1', site_id: null, name: 'Rack 1', ru_height: 42,
  enclosure_profile: 'apc', power_domain: 'ac',
};

function node(id: string, deviceTypeId: string, installed?: NodeModel['installed_modules']): NodeModel {
  return {
    id, project_id: 'p1', name: id, kind: 'switch', nos: 'forgeos', mode: 'sim', x: 0, y: 0,
    interfaces: [], config_ref: null, status: 'stopped', rack_id: 'r1', ru_start: 1, ru_span: 1,
    device_type_id: deviceTypeId, installed_modules: installed,
  };
}

const switchPack: CatalogEntry = {
  id: 'test:sw', name: 'Switch', category: 'wired', icon: 'switch', description: '', builtin: true,
  physical: { ru: 1 },
  slots: [
    { id: 'psu1', slot_type: 'psu', accepts: ['psu'] },
    { id: 'psu2', slot_type: 'psu', accepts: ['psu'] },
  ],
};

const plantPack: CatalogEntry = {
  id: 'test:plant', name: 'DC plant', category: 'power', icon: 'switch', description: '', builtin: true,
  physical: { ru: 2 }, power_source: { kind: 'rectifier-plant', outlets: [{ type: 'dc-breaker-load', count: 8 }] },
};

function psu(input: 'ac' | 'dc', inlet_type: ModuleType['inlet_type']): ModuleType {
  return {
    part: `PSU-${input.toUpperCase()}`, display_name: `PSU ${input}`, vendor: 'Test', category: 'psu',
    width: 'full', consumes: 1, ports: [], field_provenance: {}, input, inlet_type,
  };
}

describe('rack power adapter', () => {
  it('defaults to AC and a rectifier plant selects DC', () => {
    const sw = node('sw', switchPack.id);
    const plant = node('plant', plantPack.id);
    const devices = new Map([[switchPack.id, switchPack], [plantPack.id, plantPack]]);
    expect(effectiveRackPowerDomain({ ...rack, power_domain: null }, [sw], devices)).toBe('ac');
    expect(effectiveRackPowerDomain({ ...rack, power_domain: 'dc' }, [sw], devices)).toBe('dc');
    expect(effectiveRackPowerDomain(rack, [sw, plant], devices)).toBe('dc');
  });

  it('carries the saved PSU side and actual C20 inlet to the renderer', () => {
    const sw = node('sw', switchPack.id, [
      { part: 'PSU-AC', slot_id: 'psu1', port: null, occupies: ['psu1'], licenses: [], prev_speed: null },
    ]);
    const feed: PowerFeed = {
      id: 'f1', project_id: 'p1', from_node_id: 'pdu', from_utility: null,
      from_outlet: 'iec-c20', from_outlet_group: null, to_node_id: 'sw', to_psu: 'psu1',
      to_inlet: 'iec-c20', side: 'B', phase: 'L2', power_type: 'ac', circuit_id: 'PDU-B-01',
      breaker_rating_a: 16, label: 'B',
    };
    const topology: Topology = { nodes: [sw], links: [], racks: [rack] };
    const adapted = adaptTopology(
      topology, ['r1'], new Map([[switchPack.id, switchPack]]),
      new Map([['PSU-AC', psu('ac', 'iec-c20')]]), [feed],
    )!;
    const bay = adapted.racks[0]!;
    expect(bay.powerDomain).toBe('ac');
    expect(bay.devices[0]!.powerInlets).toEqual([{
      slotId: 'psu1', domain: 'ac', inletType: 'iec-c20', part: 'PSU-AC',
      side: 'B', feedId: 'f1', circuitId: 'PDU-B-01', inferred: false, sourceDev: feed.from_node_id,
    }]);
  });

  it('passes a DC-only installed PSU through without pretending it is AC', () => {
    const sw = node('sw', switchPack.id, [
      { part: 'PSU-DC', slot_id: 'psu1', port: null, occupies: ['psu1'], licenses: [], prev_speed: null },
    ]);
    const topology: Topology = { nodes: [sw], links: [], racks: [{ ...rack, power_domain: 'dc' }] };
    const adapted = adaptTopology(
      topology, ['r1'], new Map([[switchPack.id, switchPack]]),
      new Map([['PSU-DC', psu('dc', 'dc-ring-lug')]]),
    )!;
    expect(adapted.racks[0]!.devices[0]!.powerInlets![0]).toMatchObject({
      domain: 'dc', inletType: 'dc-ring-lug', slotId: 'psu1',
    });
  });

  it('treats an external-adapter DC device as AC-side so the brick cord goes to the PDU', () => {
    const hex: CatalogEntry = {
      id: 'test:hex', name: 'hEX', category: 'wired', icon: 'router', description: '', builtin: true,
      physical: { ru: 1 }, power_supply: { kind: 'external-adapter', count: 1, input: 'dc' },
    };
    const topology: Topology = { nodes: [node('hex', hex.id)], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'], new Map([[hex.id, hex]]))!;
    expect(adapted.racks[0]!.devices[0]!.powerInlets![0]).toMatchObject({ slotId: 'fixed1', domain: 'ac', adapter: true });
  });
});
