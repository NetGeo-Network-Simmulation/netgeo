/** The size of a drawn device is the one in its pack; without one it is drawn at the default and marked approximate. */
import { describe, expect, it } from 'vitest';
import type { NodeModel, Rack, Topology } from '@/api/types';
import type { DeviceType as CatalogEntry } from '@/api/client';
import { adaptTopology } from './plantAdapter';

function node(id: string, nos: NodeModel['nos'], ruStart: number): NodeModel {
  return {
    id,
    project_id: 'p1',
    name: id,
    kind: 'switch',
    nos,
    mode: 'sim',
    x: 0,
    y: 0,
    interfaces: [],
    config_ref: null,
    status: 'stopped',
    rack_id: 'r1',
    ru_start: ruStart,
    ru_span: 1,
    device_type_id: null,
  };
}

const rack: Rack = { id: 'r1', project_id: 'p1', site_id: null, name: 'Rack1', ru_height: 42, enclosure_profile: null };

describe('plantAdapter — per-SKU chassis dimensions (§8.1)', () => {
  it('uses a removable pack asset binding for an arbitrary device slug', () => {
    const mounted = { ...node('n-pack', 'forgeos', 1), device_type_id: 'sample:novel-switch' };
    const catalog: CatalogEntry = {
      id: 'sample:novel-switch', name: 'Novel Switch', category: 'wired', icon: 'switch',
      description: '', builtin: true, vendor: 'Fixture',
      ports: [{ pattern: 'eth0', count: 1, type: 'eth' }],
      chassis_asset: 'sample:novel-switch',
    };
    const topology: Topology = { nodes: [mounted], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'], new Map([[catalog.id, catalog]]))!;
    expect(adapted.racks[0]!.devices[0]!.chassisAsset).toBe('sample:novel-switch');
  });
  it('uses passive device_class, verified dimensions and static Blender asset', () => {
    const mounted = { ...node('pdu', 'forgeos', 1), device_type_id: 'passive:rittal-pdu-7955-255' };
    const catalog: CatalogEntry = {
      id: 'passive:rittal-pdu-7955-255', name: 'Rittal PDU 7955.255',
      category: 'passive', icon: 'pdu', description: '', builtin: true, vendor: 'Rittal',
      device_class: 'pdu',
      physical: { ru: 1, form_factor: '1U-horizontal-pdu-19in-via-kit', width_mm: 440, depth_mm: 135 },
      ports: [{ pattern: 'outlet{n}', count: 8, type: 'c13' }],
    };
    const topology: Topology = { nodes: [mounted], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'], new Map([[catalog.id, catalog]]))!;
    const device = adapted.racks[0]!.devices[0]!;
    expect(device.kind).toBe('pdu');
    expect(device.bodyWidthM).toBeCloseTo(0.440, 5);
    expect(device.bodyDepthM).toBeCloseTo(0.135, 5);
    expect(device.chassisAsset).toBe('chassis-rittal-pdu-7955-255');
  });
  it('takes a tall device RU span from its pack instead of trusting a stale node value', () => {
    const mounted = { ...node('x7', 'vrp', 1), kind: 'olt' as const, device_type_id: 'olt:huawei-ma5800-x7-chassis' };
    const catalog: CatalogEntry = {
      id: 'olt:huawei-ma5800-x7-chassis', name: 'Huawei MA5800-X7', category: 'fiber', icon: 'olt',
      description: '', builtin: true, vendor: 'Huawei', physical: { ru: 6, form_factor: 'olt-chassis-6u' },
    };
    const topology: Topology = { nodes: [mounted], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'], new Map([[catalog.id, catalog]]))!;
    expect(adapted.racks[0]!.devices[0]!.h).toBe(6);
  });
  const drawn = (physical: CatalogEntry['physical'], extra: Partial<CatalogEntry> = {}) => {
    const catalog: CatalogEntry = { id: 'x:box', name: 'Box', category: 'wired', description: '', builtin: true, vendor: 'Cisco', physical, ...extra };
    const topology: Topology = { nodes: [{ ...node('n1', 'ios', 1), device_type_id: 'x:box' }], links: [], racks: [rack] };
    return adaptTopology(topology, ['r1'], new Map([[catalog.id, catalog]]))!.racks[0]!.devices[0]!;
  };
  it('draws the size the pack states', () => {
    expect(drawn({ width_mm: 443, depth_mm: 224 })).toMatchObject({ bodyWidthM: 0.443, bodyDepthM: 0.224, generic: false });
  });
  it('marks a size nobody publishes, or one that is only estimated, as approximate', () => {
    expect(drawn({ ru: 1 })).toMatchObject({ bodyWidthM: undefined, bodyDepthM: undefined, generic: true });
    expect(drawn({ width_mm: 442, depth_mm: 65 }, { size_estimated: true }).generic).toBe(true);
  });
  it('cables the ports of a module after those of the chassis, and never a virtual interface', () => {
    const catalog: CatalogEntry = { id: 'x:box', name: 'Box', category: 'wired', description: '', builtin: true, vendor: 'Cisco',
      ports: [{ type: 'console', count: 1 }, { type: 'eth', count: 2 }, { type: 'wifi', count: 1 }] };
    const iface = (name: string, type: string) => ({ id: name, node_id: 'n1', name, type }) as NodeModel['interfaces'][number];
    const n = { ...node('n1', 'ios', 1), device_type_id: 'x:box',
      interfaces: [iface('Gi1', 'eth'), iface('Gi2', 'eth'), iface('radio0', 'wifi'), iface('Te1', 'sfp'), iface('Loopback0', 'eth')] };
    const dev = adaptTopology({ nodes: [n], links: [], racks: [rack] }, ['r1'], new Map([[catalog.id, catalog]]))!.racks[0]!.devices[0]!;
    expect(dev.portNames).toEqual(['Gi1', 'Gi2', 'Te1']);
    expect(dev.portGroups).toEqual([{ type: 'rj45', count: 2 }, { type: 'sfp28', count: 1 }]);
  });

  it.each(['switch', 'firewall', 'router', 'server', 'olt'] as const)('a %s with no catalog device is never drawn as a named product (RC4 F14)', (kind) => {
    const topology: Topology = { nodes: [{ ...node('fw', 'junos', 1), kind }], links: [], racks: [rack] };
    const dev = adaptTopology(topology, ['r1'])!.racks[0]!.devices[0]!;
    expect(dev.chassisAsset).toBeUndefined();
    expect(dev.brand).toBe('NetGeo');
    expect(dev.generic).toBe(true);
  });
});
