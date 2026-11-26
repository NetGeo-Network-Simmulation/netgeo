/**
 * NG-PH3D 3b-2: proves the §8.1-sourced per-SKU chassis override actually
 * reaches DeviceDef, and that a curated model whose dimensions are
 * UNVERIFIED (arista-7050cx3-32s) falls back to the generic default instead
 * — carrying the same "approximate shape" marker `def.generic` drives
 * elsewhere (faceTexture()'s dashed hachure border).
 */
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
  it('a model with verified chassisMm (MikroTik CRS317) gets real body dims and no approximate marker', () => {
    const topology: Topology = { nodes: [node('n1', 'routeros', 1)], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'])!;
    const dev = adapted.racks[0]!.devices.find((d) => d.id === 'n1')!;
    expect(dev.bodyWidthM).toBeCloseTo(0.443, 5);
    expect(dev.bodyDepthM).toBeCloseTo(0.224, 5);
    expect(dev.chassisAsset).toBe('chassis-mikrotik-crs317');
    expect(dev.generic).toBe(false);
  });

  it('a curated model with UNVERIFIED dims (Arista 7050CX3-32S) falls back to the generic default and is marked approximate', () => {
    const topology: Topology = { nodes: [node('n2', 'eos', 1)], links: [], racks: [rack] };
    const adapted = adaptTopology(topology, ['r1'])!;
    const dev = adapted.racks[0]!.devices.find((d) => d.id === 'n2')!;
    expect(dev.bodyWidthM).toBeUndefined();
    expect(dev.bodyDepthM).toBeUndefined();
    expect(dev.generic).toBe(true);
  });

  it('two verified models with different §8.1 numbers produce different body dims (CRS317 vs QFX5120)', () => {
    const topology: Topology = {
      nodes: [node('n1', 'routeros', 1), node('n4', 'junos', 2)],
      links: [],
      racks: [rack],
    };
    const adapted = adaptTopology(topology, ['r1'])!;
    const crs317 = adapted.racks[0]!.devices.find((d) => d.id === 'n1')!;
    const qfx = adapted.racks[0]!.devices.find((d) => d.id === 'n4')!;
    expect(crs317.bodyWidthM).not.toBeCloseTo(qfx.bodyWidthM!, 3);
    expect(crs317.bodyDepthM).not.toBeCloseTo(qfx.bodyDepthM!, 2);
  });

  it.each(['firewall', 'router', 'server'] as const)('a generic %s with no pack never borrows a NOS-matched switch SKU (RC4 F14)', (kind) => {
    const topology: Topology = { nodes: [{ ...node('fw', 'junos', 1), kind }], links: [], racks: [rack] };
    const dev = adaptTopology(topology, ['r1'])!.racks[0]!.devices[0]!;
    expect(dev.chassisAsset).toBeUndefined();
    expect(dev.brand).toBe('NetGeo');
    expect(dev.generic).toBe(true);
  });
});
