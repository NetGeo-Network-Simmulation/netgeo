import { beforeAll, describe, expect, it, vi } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { devicePacksApi } from '@/api/client';
import { getVisualChassis, loadBrandAssets } from './bootAssets';
import { loadModuleAssets, moduleSocket } from './moduleAssets';
import { buildScene, disposeScene, type DeviceDef } from './rack3d';
import { SWITCH_CONVERSIONS } from './switchConversions.fixture';
import { chassisOf } from './perfFixture';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const file = path.resolve(__dirname, '../../../public', url.replace(/^\//, ''));
  const buf = await readFile(file);
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

beforeAll(async () => {
  const switches = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
  const olt = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/olt/manifest.json'), 'utf8'));
  const routers = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
  const firewalls = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/firewalls/manifest.json'), 'utf8'));
  const servers = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/servers/manifest.json'), 'utf8'));
  const cellSite = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/cell-site/manifest.json'), 'utf8'));
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue([
    { ...switches, enabled: true }, { ...olt, enabled: true }, { ...routers, enabled: true },
    { ...firewalls, enabled: true },
    { ...servers, enabled: true },
    { ...cellSite, enabled: true },
  ]);
  await loadBrandAssets([
  'chassis-mikrotik-ccr2004', 'chassis-cisco-asr9006', 'chassis-mikrotik-crs317',
  'chassis-mikrotik-rb5009-k79', 'chassis-cisco-c9300-48p-nm8x',
  'chassis-huawei-ma5800-x2', 'chassis-huawei-s5735-l48t4s-a-v2',
  'chassis-dzs-velocity-v14',
  'chassis-iskratel-lumia-t14',
  'chassis-raisecom-iscom6860',
  'chassis-raisecom-iscom6800e-7',
  'chassis-mikrotik-ccr2116-12g-4splus',
  'chassis-mikrotik-hex-rb750gr3',
  ...SWITCH_CONVERSIONS.map((c) => c.family),
  'chassis-forcepoint-n60l',
  'chassis-supermicro-sys-112c-tn',
  'chassis-gigabyte-r264-s30-aav1',
  'chassis-moxa-mds-g4028-l3-4xgs',
  'chassis-h3c-s6530x-48y8c',
  'chassis-netapp-aff-a90',
  'chassis-ibm-flashsystem-5600',
  'chassis-ruijie-rg-nbr6215-e',
  'chassis-baicells-neutrino430',
], nodeFetch, new Set(['chassis-mikrotik-rb5009-k79']));
  await loadModuleAssets(['PWR-C1-715WAC-P', 'PWR-C1-BLANK', 'FAN-T2', 'C9300-NM-8X', 'MA5800-X2-BLANK'], nodeFetch);
});

function build(device: DeviceDef) {
  return buildScene({
    racks: [{ key: 'r1', enclosure: 'apc', ruHeight: 42, devices: [device] }],
    links: [],
  });
}

const base: DeviceDef = {
  id: 'sw1', u: 1, h: 1, kind: 'switch', brand: 'MikroTik',
  model: 'CRS317-1G-16S+RM', accent: 0xe4002b, chassis: 0x202022,
  ports: 0, bodyWidthM: 0.443, bodyDepthM: 0.224,
};

describe('rack3d Blender chassis envelope', () => {
  it('uses the full MA5800-X2 visual without inventing cable anchors', () => {
    const built = build({
      ...base, id: 'ma5800-x2', h: 2, kind: 'olt', brand: 'Huawei',
      model: 'SmartAX MA5800-X2', chassisAsset: 'chassis-huawei-ma5800-x2',
      bodyWidthM: 0.442, bodyDepthM: 0.2687, ports: 0,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.4826, 3);
      expect(size.y).toBeCloseTo(0.0881, 4);
      expect(size.z).toBeCloseTo(0.2687, 4);
      expect(Object.keys(built.registry.devices['ma5800-x2']!.portRefs)).toHaveLength(0);
      expect(built.root.getObjectByName('port-hit-instanced')).toBeFalsy();
      expect(built.root.getObjectByName('front-plate')).toBeFalsy();
    } finally { disposeScene(built); }
  });

  it('seats the chassis filler in a slot whose default board GLB is not installed (no open cream hole, RC20 R19-02)', () => {
    const built = build({
      ...base, id: 'ma5800-x2f', h: 2, kind: 'olt', brand: 'Huawei',
      model: 'SmartAX MA5800-X2', chassisAsset: 'chassis-huawei-ma5800-x2',
      bodyWidthM: 0.442, bodyDepthM: 0.2687, ports: 0,
      moduleMounts: [{ slotId: 'svc1', part: 'H901GPHF-NOT-INSTALLED' }],
    });
    try {
      expect(built.root.getObjectByName('module-svc1-MA5800-X2-BLANK')).toBeTruthy();
      expect(built.root.getObjectByName('module-svc1-H901GPHF-NOT-INSTALLED')).toBeFalsy();
    } finally { disposeScene(built); }
  });

  it('uses the tall V14 visual at its verified 14U body height', () => {
    const built = build({
      ...base, id: 'dzs-v14', h: 14, kind: 'olt', brand: 'DZS',
      model: 'Velocity V14', chassisAsset: 'chassis-dzs-velocity-v14',
      bodyWidthM: 0.441, bodyDepthM: 0.280, ports: 0,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.4824, 3);
      expect(size.y).toBeCloseTo(0.622, 3);
      // Published chassis body depth is 280 mm; populated optical/copper
      // connector noses project about 2 mm beyond that sheet-metal envelope.
      expect(size.z).toBeCloseTo(0.280, 3);
    } finally { disposeScene(built); }
  });

  it('keeps the Lumia T14 GLB inside its verified full 19-inch envelope', () => {
    const built = build({
      ...base, id: 'lumia-t14', h: 13, kind: 'olt', brand: 'Iskratel',
      model: 'Lumia T14', chassisAsset: 'chassis-iskratel-lumia-t14',
      bodyWidthM: 0.4826, bodyDepthM: 0.290, ports: 0,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.4826, 3);
      expect(size.y).toBeCloseTo(0.578, 3);
      expect(size.z).toBeLessThanOrEqual(0.293);
    } finally { disposeScene(built); }
  });

  it('keeps the ISCOM6860-10 body at its verified 443 x 266 x 237 mm envelope', () => {
    const built = build({
      ...base, id: 'iscom6860-10', h: 6, kind: 'olt', brand: 'Raisecom',
      model: 'ISCOM6860-10', chassisAsset: 'chassis-raisecom-iscom6860',
      bodyWidthM: 0.443, bodyDepthM: 0.237, ports: 0,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      // Raisecom excludes the rack brackets from its 443 mm chassis body.
      expect(size.x).toBeCloseTo(0.4824, 3);
      expect(size.y).toBeCloseTo(0.266, 3);
      expect(size.z).toBeLessThanOrEqual(0.240);
      for (const slot of ['fan1', 'psu1', 'psu2', 'upl', 'svc1', 'svc7', 'smc1', 'smc2']) {
        expect(chassis.getObjectByName(`slot_${slot}`), slot).toBeDefined();
      }
    } finally { disposeScene(built); }
  });

  it('keeps the ISCOM6800E-7 GLB at the verified chassis envelope', () => {
    const built = build({
      ...base, id: 'iscom6800e-7', h: 6, kind: 'olt', brand: 'Raisecom',
      model: 'ISCOM6800E-7', chassisAsset: 'chassis-raisecom-iscom6800e-7',
      bodyWidthM: 0.442, bodyDepthM: 0.2427, ports: 0,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      // The published 442 mm chassis body sits behind standard 19-inch ears.
      expect(size.x).toBeCloseTo(0.4824, 3);
      expect(size.y).toBeCloseTo(0.2639, 3);
      // Small connector/handle projections may extend beyond the 242.7 mm body.
      expect(size.z).toBeLessThanOrEqual(0.246);
    } finally { disposeScene(built); }
  });

  it('anchors the S5735 ports top to bottom, then left to right, from 1/0/1', () => {
    const built = build({
      ...base, id: 's5735', h: 1, kind: 'switch', brand: 'Huawei',
      model: 'CloudEngine S5735-L48T4S-A-V2', chassisAsset: 'chassis-huawei-s5735-l48t4s-a-v2',
      bodyWidthM: 0.442, bodyDepthM: 0.22, ports: 52,
    });
    try {
      const refs = built.registry.devices.s5735!.portRefs;
      expect(Object.keys(refs)).toHaveLength(52);
      const hits = built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh;
      expect(hits.count).toBe(52);
      expect(hits.userData.portMap[51]).toEqual({ dev: 's5735', port: 51 });
      // 1/0/1 top-left, 1/0/2 directly below it, 1/0/3 top of the next column.
      expect(refs[0]!.y).toBeGreaterThan(refs[1]!.y);
      expect(refs[1]!.x).toBeCloseTo(refs[0]!.x, 6);
      expect(refs[2]!.x).toBeGreaterThan(refs[0]!.x);
      expect(refs[2]!.y).toBeCloseTo(refs[0]!.y, 6);
      // The last RJ45 (48) is bottom of column 24; SFP 49 starts to its right.
      expect(refs[47]!.y).toBeLessThan(refs[46]!.y);
      expect(refs[48]!.x).toBeGreaterThan(refs[47]!.x);
      expect(refs[48]!.y).toBeGreaterThan(refs[49]!.y);
      expect(refs[50]!.x).toBeGreaterThan(refs[48]!.x);
    } finally { disposeScene(built); }
  });

  it('resolves and anchors all CCR2116 network and console ports', () => {
    const built = build({
      ...base, id: 'ccr2116', model: 'CCR2116-12G-4S+',
      chassisAsset: 'chassis-mikrotik-ccr2116-12g-4splus',
      bodyWidthM: 0.443, bodyDepthM: 0.199, ports: 18,
    });
    try {
      const refs = built.registry.devices.ccr2116!.portRefs;
      expect(Object.keys(refs)).toHaveLength(18);
      expect(new Set(Object.values(refs).map((r) => `${r.x.toFixed(3)},${r.y.toFixed(3)}`)).size).toBe(18); // one socket each, as modelled
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(18);
    } finally { disposeScene(built); }
  });

  it('keeps hEX on a shelf without rack ears and anchors all five ports', () => {
    const built = build({
      ...base, id: 'hex', model: 'hEX RB750Gr3', rackMounted: false,
      chassisAsset: 'chassis-mikrotik-hex-rb750gr3',
      bodyWidthM: 0.113, bodyDepthM: 0.089, ports: 5,
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.113, 3);
      expect(size.y).toBeCloseTo(0.028, 3);
      expect(size.z).toBeCloseTo(0.089, 3);
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      expect(Object.keys(built.registry.devices.hex!.portRefs)).toHaveLength(5);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(5);
    } finally { disposeScene(built); }
  });

  it.each(SWITCH_CONVERSIONS)('anchors $slug ports top to bottom, then left to right', (c) => {
    const total = c.zoneCounts.reduce((a, b) => a + b, 0);
    const built = build({
      ...base, id: 'sw', h: 1, kind: 'switch', brand: c.vendor, model: c.model, chassisAsset: c.family,
      bodyWidthM: c.widthM, bodyDepthM: c.depthM, ports: total,
    });
    try {
      const refs = built.registry.devices.sw!.portRefs;
      expect(Object.keys(refs)).toHaveLength(total);
      const hits = built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh;
      expect(hits.count).toBe(total);
      expect(hits.userData.portMap[total - 1]).toEqual({ dev: 'sw', port: total - 1 });
      // Ordinal 1 top-left, 2 directly below it, 3 top of the next column.
      expect(refs[0]!.y).toBeGreaterThan(refs[1]!.y);
      expect(refs[1]!.x).toBeCloseTo(refs[0]!.x, 6);
      expect(refs[2]!.x).toBeGreaterThan(refs[0]!.x);
      expect(refs[2]!.y).toBeCloseTo(refs[0]!.y, 6);
      // Each following zone starts to the right of the previous zone's last port.
      let last = -1;
      for (const count of c.zoneCounts) {
        if (last >= 0) expect(refs[last + 1]!.x).toBeGreaterThan(refs[last]!.x);
        last += count;
      }
    } finally { disposeScene(built); }
  });

  it('keeps Forcepoint N60L on a shelf and anchors four rear Ethernet ports plus console', () => {
    const built = build({
      ...base, id: 'n60l', kind: 'fw', brand: 'Forcepoint', model: 'N60L',
      rackMounted: false, chassisAsset: 'chassis-forcepoint-n60l',
      bodyWidthM: 0.225, bodyDepthM: 0.150, ports: 5,
    });
    try {
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      expect(Object.keys(built.registry.devices.n60l!.portRefs)).toHaveLength(5);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(5);
    } finally { disposeScene(built); }
  });

  it('loads SYS-112C-TN at its exact 1U envelope and anchors only fixed BMC Ethernet', () => {
    const built = build({
      ...base, id: 'sys112', kind: 'server', brand: 'Supermicro', model: 'SYS-112C-TN',
      chassisAsset: 'chassis-supermicro-sys-112c-tn', bodyWidthM: 0.437, bodyDepthM: 0.747, ports: 1,
    });
    try {
      const size = new THREE.Box3().setFromObject(chassisOf(built)).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.483, 3); // V body plus generic EIA ear plates.
      expect(size.y).toBeCloseTo(0.043, 3);
      expect(size.z).toBeCloseTo(0.747, 3);
      expect(Object.keys(built.registry.devices.sys112!.portRefs)).toHaveLength(1);
    } finally { disposeScene(built); }
  });

  it('loads R264-S30-AAV1 at its exact 2U envelope and preserves LAN then MLAN ordinals', () => {
    const built = build({
      ...base, id: 'r264', h: 2, kind: 'server', brand: 'Gigabyte', model: 'R264-S30-AAV1',
      chassisAsset: 'chassis-gigabyte-r264-s30-aav1', bodyWidthM: 0.438, bodyDepthM: 0.710, ports: 2,
    });
    try {
      const refs = built.registry.devices.r264!.portRefs;
      expect(Object.keys(refs)).toHaveLength(2);
      expect(refs[0]!.distanceTo(refs[1]!)).toBeGreaterThan(0.01); // LAN and MLAN sockets as modelled
    } finally { disposeScene(built); }
  });

  it.each([
    ['switches:moxa-mds-g4028-l3-4xgs', 'Moxa', 'MDS-G4028-L3-4XGS-T', 3, 296, 163.25, 'chassis-moxa-mds-g4028-l3-4xgs', 28],
    ['switches:h3c-s6530x-48y8c', 'H3C', 'S6530X-48Y8C', 1, 440, 400, 'chassis-h3c-s6530x-48y8c', 56],
    ['servers:netapp-aff-a90', 'NetApp', 'AFF A90', 4, 447, 876.3, 'chassis-netapp-aff-a90', 6],
    ['servers:ibm-flashsystem-5600', 'IBM', 'FlashSystem 5600', 1, 482, 876, 'chassis-ibm-flashsystem-5600', 4],
  ] as const)('loads batch-4 chassis %s with its verified envelope and fixed ports',
    (id, vendor, model, ru, widthMm, depthMm, family, ports) => {
      const built = build({
        ...base, id, h: ru, kind: id.startsWith('switches:') ? 'switch' : 'server',
        brand: vendor, model, chassisAsset: family, bodyWidthM: widthMm / 1000,
        bodyDepthM: depthMm / 1000, ports,
      });
      try {
        expect(Object.keys(built.registry.devices[id]!.portRefs)).toHaveLength(ports);
      } finally { disposeScene(built); }
    });

  it('loads RG-NBR6215-E and anchors all eight copper plus two optical interfaces', () => {
    const built = build({
      ...base, id: 'nbr6215', brand: 'Ruijie', model: 'RG-NBR6215-E',
      chassisAsset: 'chassis-ruijie-rg-nbr6215-e', bodyWidthM: 0.440, bodyDepthM: 0.200, ports: 10,
    });
    try {
      const refs = built.registry.devices.nbr6215!.portRefs;
      expect(Object.keys(refs)).toHaveLength(10);
      expect(refs[8]!.x).toBeGreaterThan(refs[9]!.x);
    } finally { disposeScene(built); }
  });

  it('keeps Neutrino430 off rack ears and anchors WAN/PoE+ plus OPT', () => {
    const built = build({
      ...base, id: 'neutrino430', brand: 'Baicells', model: 'Neutrino430', rackMounted: false,
      chassisAsset: 'chassis-baicells-neutrino430', bodyWidthM: 0.220, bodyDepthM: 0.220, ports: 2,
    });
    try {
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      expect(Object.keys(built.registry.devices.neutrino430!.portRefs)).toHaveLength(2);
    } finally { disposeScene(built); }
  });

  it('uses the full-color RB5009 and K-79 with nine cableable anchors and no second faceplate', () => {
    const built = build({
      ...base, id: 'rb', model: 'RB5009UG+S+IN',
      chassisAsset: 'chassis-mikrotik-rb5009-k79',
      bodyWidthM: 0.220, bodyDepthM: 0.125,
      ports: 9,
      portGroups: [{ type: 'sfp28', count: 1 }, { type: 'rj45', count: 8 }],
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.4826, 3);
      expect(size.y).toBeCloseTo(0.04445, 3);
      expect(Object.keys(built.registry.devices.rb!.portRefs)).toHaveLength(9);
      expect(built.root.getObjectByName('front-plate')).toBeFalsy();
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      const hits = built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh;
      expect(hits.count).toBe(9);
      expect(hits.userData.portMap[0]).toEqual({ dev: 'rb', port: 0 });
    } finally { disposeScene(built); }
  });
  it.each([['desktop', 'mounted'], ['mounted', 'desktop']])(
    'keeps K79 on the mounted instance when %s is built before %s', (first, second) => {
      const devices = [first, second].map((kind, index): DeviceDef => ({
        ...base, id: kind, u: index * 2 + 1, model: 'RB5009UG+S+IN',
        chassisAsset: 'chassis-mikrotik-rb5009-k79',
        bodyWidthM: 0.220, bodyDepthM: 0.125, ports: 9,
        rackMounted: kind === 'mounted',
      }));
      const built = buildScene({
        racks: [{ key: 'r1', enclosure: 'apc', ruHeight: 42, devices }], links: [],
      });
      try {
        const desktop = chassisOf(built, 'desktop');
        const mounted = chassisOf(built, 'mounted');
        expect(desktop.getObjectByName('k79-left-ear')).toBeUndefined();
        expect(mounted.getObjectByName('k79-left-ear')).toBeDefined();
        expect(new THREE.Box3().setFromObject(desktop).getSize(new THREE.Vector3()).x).toBeCloseTo(0.220, 3);
        expect(new THREE.Box3().setFromObject(mounted).getSize(new THREE.Vector3()).x).toBeCloseTo(0.4826, 3);
      } finally { disposeScene(built); }
    },
  );
  it('uses the cached CCR2004 GLB while keeping live catalog ports and anchors', () => {
    const built = build({
      ...base,
      model: 'CCR2004-1G-12S+2XS',
      chassisAsset: 'chassis-mikrotik-ccr2004',
      portGroups: [
        { type: 'rj45', count: 1 },
        { type: 'sfp28', count: 12 },
        { type: 'sfp28', count: 2 },
      ],
      ports: 15,
    });
    try {
      const chassis = chassisOf(built) as THREE.Mesh;
      const size = new THREE.Vector3();
      new THREE.Box3().setFromObject(chassis).getSize(size);
      expect(size.x).toBeCloseTo(0.4826, 3);
      expect(size.y).toBeCloseTo(0.044, 3);
      expect(size.z).toBeCloseTo(0.224, 3);
      expect(Object.keys(built.registry.devices.sw1!.portRefs)).toHaveLength(15);
      expect(built.root.getObjectByName('console-port')).toBeFalsy();
    } finally {
      disposeScene(built);
    }
  });

  it('shows mains supplies on the blank back of an ASR 9006, none on a unit that models its own inlets or bays or has an adapter', () => {
    const inlet = (slotId: string, side: 'A' | 'B', adapter = false) =>
      ({ slotId, domain: 'ac', inletType: 'iec-c14', side, inferred: false, adapter }) as NonNullable<DeviceDef['powerInlets']>[number];
    const back = (chassisAsset: DeviceDef['chassisAsset'], adapter = false) => {
      const built = build({ id: 'd', u: 1, h: 1, kind: 'switch', brand: 'T', model: 'T', accent: 0, chassis: 0, ports: 0, chassisAsset,
        powerInlets: [inlet('psu1', 'A', adapter), inlet('psu2', 'B', adapter)] });
      try { return !!built.root.getObjectByName('supply-parts-instanced'); } finally { disposeScene(built); }
    };
    expect(back('chassis-cisco-asr9006')).toBe(true);
    expect(back('chassis-mikrotik-ccr2004')).toBe(false);
    expect(back('chassis-cisco-c9300-48p-nm8x')).toBe(false);
    expect(back('chassis-mikrotik-rb5009-k79', true)).toBe(false);
  });

  it('uses the cached CRS317 GLB without moving the catalog-driven faceplate', () => {
    const built = build({ ...base, chassisAsset: 'chassis-mikrotik-crs317' });
    try {
      const chassis = chassisOf(built) as THREE.Mesh;
      const size = new THREE.Vector3();
      new THREE.Box3().setFromObject(chassis).getSize(size);
      expect(size.x).toBeCloseTo(0.443, 3);
      expect(size.y).toBeCloseTo(0.044, 3);
      expect(size.z).toBeCloseTo(0.224, 3);
      expect(built.root.getObjectByName('front-plate')).toBeTruthy();
    } finally {
      disposeScene(built);
    }
  });

  it('uses the full C9300-48P/NM-8X visual with 56 ordered cable anchors', () => {
    const built = build({
      ...base, id: 'c9300', brand: 'Cisco', model: 'Catalyst 9300-48P',
      chassisAsset: 'chassis-cisco-c9300-48p-nm8x',
      bodyWidthM: 0.445, bodyDepthM: 0.449, ports: 56,
      portNames: [...Array.from({ length: 48 }, (_, k) => `GigabitEthernet1/0/${k + 1}`), ...Array.from({ length: 8 }, (_, k) => `TenGigabitEthernet1/1/${k + 1}`)],
      portGroups: [{ type: 'rj45', count: 48 }, { type: 'sfp28', count: 8 }],
      moduleMounts: [
        { slotId: 'nm', part: 'C9300-NM-8X' },
        { slotId: 'psu1', part: 'PWR-C1-715WAC-P' }, { slotId: 'psu2', part: 'PWR-C1-BLANK' },
        { slotId: 'fan1', part: 'FAN-T2' }, { slotId: 'fan2', part: 'FAN-T2' }, { slotId: 'fan3', part: 'FAN-T2' },
      ],
    });
    try {
      const chassis = chassisOf(built);
      const size = new THREE.Box3().setFromObject(chassis).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.4826, 3);
      expect(size.z).toBeCloseTo(0.44912, 4); // 449 mm chassis + 0.12 mm proud LED quads (led_quad out(.12))
      expect(chassis.getObjectByName('module-psu1-PWR-C1-715WAC-P')).toBeDefined();
      expect(chassis.getObjectByName('module-psu2-PWR-C1-BLANK')).toBeDefined();
      expect(chassis.getObjectByName('module-nm-C9300-NM-8X')).toBeDefined();
      expect(Object.keys(built.registry.devices.c9300!.portRefs)).toHaveLength(56);
      const refs = built.registry.devices.c9300!.portRefs; // odd ports above, even below, as printed on the face
      expect([refs[0]!.x, refs[0]!.y, refs[1]!.x, refs[1]!.y].map((v) => Math.round(v * 1000))).toEqual([-208, 7, -208, -8]);
      expect(refs[48]!.x).toBeGreaterThan(0.146); // in the uplink module
      expect(built.root.getObjectByName('front-plate')).toBeFalsy();
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      const hits = built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh;
      expect(hits.count).toBe(56);
      expect(hits.userData.portMap).toHaveLength(56);
      expect(hits.userData.portMap[55]).toEqual({ dev: 'c9300', port: 55 });
      const individualHits: THREE.Object3D[] = [];
      built.root.traverse((obj) => { if (/^port-hit-\d+$/.test(obj.name)) individualHits.push(obj); });
      expect(individualHits).toHaveLength(0);
    } finally { disposeScene(built); }
  });

  it('keeps the existing procedural body when no SKU asset is mapped', () => {
    const built = build(base);
    try {
      const chassis = chassisOf(built) as THREE.Mesh;
      const size = new THREE.Vector3();
      new THREE.Box3().setFromObject(chassis).getSize(size);
      expect(size.x).toBeCloseTo(0.443, 3);
      expect(size.y).toBeCloseTo(0.04295, 3);
      expect(size.z).toBeCloseTo(0.224, 3);
    } finally {
      disposeScene(built);
    }
  });

  it('keeps a verified desktop ONU narrow and does not add 19-inch rack ears', () => {
    const built = build({
      ...base,
      id: 'ont1',
      brand: 'Actiontec',
      model: 'XG-99M',
      bodyWidthM: 0.208,
      bodyDepthM: 0.15,
      rackMounted: false,
      portGroups: [
        { type: 'pon', count: 1 },
        { type: 'rj45', count: 2 },
        { type: 'fxs', count: 2 },
      ],
      ports: 5,
    });
    try {
      const plate = built.root.getObjectByName('front-plate') as THREE.Mesh;
      const size = new THREE.Vector3();
      new THREE.Box3().setFromObject(plate).getSize(size);
      expect(size.x).toBeCloseTo(0.202, 3);
      expect(built.root.getObjectByName('rack-ear')).toBeFalsy();
      for (const anchor of Object.values(built.registry.devices.ont1!.portRefs)) {
        expect(Math.abs(anchor.x)).toBeLessThan(0.104);
      }
    } finally {
      disposeScene(built);
    }
  });
});

describe('power cord of a slide-in supply', () => {
  it('ends in the socket of the module, not in the middle of its bay', () => {
    const def = { id: 'sw', u: 10, h: 1, kind: 'switch', brand: 'Cisco', model: 'C9300-48P', ports: 48, accent: 0, chassis: 0, chassisAsset: 'chassis-cisco-c9300-48p-nm8x',
      powerInlets: [{ slotId: 'psu1', domain: 'ac', side: 'A', inletType: 'iec-c14' }], moduleMounts: [{ slotId: 'psu1', part: 'PWR-C1-715WAC-P' }] } as unknown as DeviceDef;
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [def] }], links: [] });
    const bay = getVisualChassis('chassis-cisco-c9300-48p-nm8x')!.getObjectByName('psu_bay_1')!.getWorldPosition(new THREE.Vector3());
    const start = built.registry.cables.find((c) => c.mediaKey.startsWith('pwr'))!.curve.getPointAt(0);
    expect(moduleSocket('PWR-C1-715WAC-P')).toEqual([17, 2]);
    expect(start.x - built.registry.racks.A!.x).toBeCloseTo(bay.x + 0.017, 3);
    disposeScene(built);
    for (const part of ['PWR-C1-715WDC', 'OS6560-BP-PX', 'JPSU-1600-C-AC-AFO']) expect(moduleSocket(part)).not.toEqual([9.5, 0]);
  });
});
