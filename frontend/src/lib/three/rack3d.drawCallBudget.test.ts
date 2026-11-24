/**
 * Sesi LOD tuning (2026-09-02) — locks in the draw-call budget for a dense
 * plant scenario (2 x 42U racks, 78 devices, mixed switch/server/patch-
 * panel/ODF/duct — docs/qa/draw-call-inventory-2026-09-01.md's own scenario
 * definition) so the RJ45/LC port-detail instancing this slice added can't
 * silently regress back to one mesh per port.
 *
 * Pure structural count, not a render: jsdom has no WebGL
 * (webglAvailable() is always false there), so this counts drawable objects
 * in the built scene graph via root.traverse() — the same objects a real
 * renderer.info.render.calls would submit one draw call each for at the
 * near-LOD state (every fineDetail object visible; visibility doesn't
 * remove an object from the graph, so the raw count already reflects the
 * worst case). Cross-checked against a real headless-Chromium
 * renderer.info reading during this slice's own verification (not
 * committed — see docs/qa/2026-09-02-lod.md, local-only): 1984 draw calls
 * for the exact scenario measured there vs ~2051 objects for this test's
 * own (slightly different link topology) fixture — same order, both well
 * under budget; the two aren't required to match exactly.
 */
import { describe, expect, it, beforeAll, vi } from 'vitest';
import { glbFile } from './testGlbPath';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { applyLod, buildScene, disposeScene, lodViewFor, type BuildOptions, type DeviceDef, type LinkDef } from './rack3d';
import { loadBootAssets, loadBrandAssets } from './bootAssets';
import { devicePacksApi } from '@/api/client';
import { SWITCH_CONVERSIONS } from './switchConversions.fixture';
import { chassisOf, countDrawCalls, gpuTextureBytes, loadPerfAssets, syntheticPlant } from './perfFixture';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const file = glbFile(url);
  const buf = await readFile(file);
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

// production loads the rj45/lc boot + sfp/qsfp cage .glb assets over fetch
// before the first real scene build (App-level loadBootAssets() call) — do
// the same here so this budget reflects the real steady-state scene, not
// the pre-asset-load procedural fallback (which is its own, separately
// tested, transient state — see rack3d.cageInstancing.test.ts /
// rack3d.instancing.test.ts).
beforeAll(async () => {
  const switches = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
  const olt = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/olt/manifest.json'), 'utf8'));
  const routers = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue([
    { ...switches, enabled: true }, { ...olt, enabled: true }, { ...routers, enabled: true },
  ]);
  await loadBootAssets(nodeFetch);
  await loadBrandAssets([
    'chassis-cisco-c9300-48p-nm8x', 'chassis-huawei-ma5800-x2',
    'chassis-huawei-s5735-l48t4s-a-v2', 'chassis-mikrotik-ccr2116-12g-4splus',
    'chassis-mikrotik-hex-rb750gr3', ...SWITCH_CONVERSIONS.map((c) => c.family),
  ], nodeFetch);
});

function dev(id: string, u: number, h: number, kind: DeviceDef['kind'], portGroups?: { type: NonNullable<DeviceDef['ptype']>; count: number }[]): DeviceDef {
  const ports = portGroups?.reduce((s, g) => s + g.count, 0) ?? 0;
  return { id, u, h, kind, brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports, portGroups };
}
function link(a: [string, number], b: [string, number], m = 'cat6a'): LinkDef {
  return { a, b, m, live: true };
}

// 78 devices total / 2 x 42U racks (39/rack), mixed like the inventory
// doc's own scenario: switches (7x 48+4port, 7x 24+4port), patch panels
// (24x rj45), ODFs (24x lc), duct panels (no front ports), servers (2U,
// 4x rj45). U budget per rack: 7+7+10+6+6+6(3x2U) = 42U exactly.
function denseRackDevices(prefix: string): DeviceDef[] {
  const out: DeviceDef[] = [];
  let ru = 1;
  for (let i = 0; i < 7; i++) { out.push(dev(`${prefix}-sw48-${i}`, ru, 1, 'switch', [{ type: 'rj45', count: 48 }, { type: 'sfp28', count: 4 }])); ru += 1; }
  for (let i = 0; i < 7; i++) { out.push(dev(`${prefix}-sw24-${i}`, ru, 1, 'switch', [{ type: 'rj45', count: 24 }, { type: 'sfp28', count: 4 }])); ru += 1; }
  for (let i = 0; i < 10; i++) { out.push(dev(`${prefix}-patch-${i}`, ru, 1, 'patch', [{ type: 'rj45', count: 24 }])); ru += 1; }
  for (let i = 0; i < 6; i++) { out.push(dev(`${prefix}-odf-${i}`, ru, 1, 'odf', [{ type: 'lc', count: 24 }])); ru += 1; }
  for (let i = 0; i < 6; i++) { out.push(dev(`${prefix}-duct-${i}`, ru, 1, 'duct')); ru += 1; }
  for (let i = 0; i < 3; i++) { out.push(dev(`${prefix}-srv-${i}`, ru, 2, 'server', [{ type: 'rj45', count: 4 }])); ru += 2; }
  return out;
}

function denseScenario(): BuildOptions {
  const rackA = denseRackDevices('a');
  const rackB = denseRackDevices('b');
  const links: LinkDef[] = [];
  for (const list of [rackA, rackB]) {
    for (let i = 0; i < list.length - 1; i++) links.push(link([list[i]!.id, 0], [list[i + 1]!.id, 1]));
  }
  return {
    racks: [
      { key: 'rack-a', enclosure: 'apc', devices: rackA, ruHeight: 42 },
      { key: 'rack-b', enclosure: 'apc', devices: rackB, ruHeight: 42 },
    ],
    links,
  };
}

function countDrawable(root: THREE.Object3D): number {
  let n = 0;
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh || (o as THREE.InstancedMesh).isInstancedMesh
      || (o as THREE.Sprite).isSprite || (o as THREE.Line).isLine) n++;
  });
  return n;
}

describe('draw-call budget (Sesi LOD tuning, 78-device dense scenario)', () => {
  it('stays under the tightened 2200 near-LOD draw-call budget', () => {
    const built = buildScene(denseScenario());
    try {
      expect(countDrawable(built.root)).toBeLessThan(2200);
    } finally {
      disposeScene(built);
    }
  }, 30_000); // 78-device scene build exceeds the 5 s default under full-suite CPU load

  it('RJ45/LC port decoration collapses to one InstancedMesh per part, not one mesh per port', () => {
    const built = buildScene(denseScenario());
    try {
      for (const name of ['rj45-cage-instanced', 'rj45-notch-instanced', 'keystone-instanced', 'port-led-instanced', 'lc-bore-instanced', 'lc-adapter-instanced']) {
        const im = built.root.getObjectByName(name) as THREE.InstancedMesh | undefined;
        expect(im, `${name} should exist`).toBeTruthy();
        expect(im!.count).toBeGreaterThan(1); // actually collapsing many ports, not a coincidental single-port case
      }
      // portMap must still resolve every instance back to a real dev/port —
      // click-to-patch picking depends on this (Rack3DElevationPanel).
      const keystoneIm = built.root.getObjectByName('keystone-instanced') as THREE.InstancedMesh;
      const map = keystoneIm.userData.portMap as { dev: string; port: number }[];
      expect(map.length).toBe(keystoneIm.count);
      expect(map.every((p) => typeof p.dev === 'string' && typeof p.port === 'number')).toBe(true);
    } finally {
      disposeScene(built);
    }
  });

  it('keeps the 56 C9300 hit targets to one draw call with an ordinal portMap', () => {
    const c9300: DeviceDef = {
      id: 'c9300', u: 1, h: 1, kind: 'switch', brand: 'Cisco',
      model: 'Catalyst 9300-48P', accent: 0x2f7fb8, ports: 56,
      bodyWidthM: 0.445, bodyDepthM: 0.449,
      chassisAsset: 'chassis-cisco-c9300-48p-nm8x',
      portGroups: [{ type: 'rj45', count: 48 }, { type: 'sfp28', count: 8 }],
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [c9300] }], links: [],
    });
    try {
      const hitDraws: THREE.Object3D[] = [];
      built.root.traverse((obj) => { if (obj.name.startsWith('port-hit')) hitDraws.push(obj); });
      expect(hitDraws).toHaveLength(1);
      const hits = hitDraws[0] as THREE.InstancedMesh;
      expect(hits.isInstancedMesh).toBe(true);
      expect(hits.count).toBe(56);
      expect(hits.userData.portMap).toHaveLength(56);
      expect(countDrawable(built.root)).toBeLessThan(150);
    } finally { disposeScene(built); }
  });

  it('keeps the 53-port S5735-L48T4S-A-V2 visual below ten draw calls', () => {
    const sw: DeviceDef = {
      id: 's5735', u: 1, h: 1, kind: 'switch', brand: 'Huawei',
      model: 'CloudEngine S5735-L48T4S-A-V2', accent: 0x6f7478, chassis: 0x5f6468,
      ports: 52, bodyWidthM: 0.442, bodyDepthM: 0.22,
      chassisAsset: 'chassis-huawei-s5735-l48t4s-a-v2',
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [sw] }], links: [],
    });
    try {
      expect(countDrawable(chassisOf(built))).toBeLessThan(10);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(52);
    } finally { disposeScene(built); }
  });

  it.each(SWITCH_CONVERSIONS)('keeps the $slug visual below ten draw calls', (c) => {
    const ports = c.zoneCounts.reduce((a, b) => a + b, 0);
    const sw: DeviceDef = {
      id: 'sw', u: 1, h: 1, kind: 'switch', brand: c.vendor, model: c.model,
      accent: 0x6f7478, chassis: 0x5f6468, ports, bodyWidthM: c.widthM, bodyDepthM: c.depthM,
      chassisAsset: c.family,
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [sw] }], links: [],
    });
    try {
      expect(countDrawable(chassisOf(built))).toBeLessThan(10);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(ports);
    } finally { disposeScene(built); }
  });

  it('keeps the CCR2116 visual and 18 hit targets below twelve draw calls', () => {
    const router: DeviceDef = {
      id: 'ccr2116', u: 1, h: 1, kind: 'switch', brand: 'MikroTik',
      model: 'CCR2116-12G-4S+', accent: 0xe4002b, chassis: 0xefede6,
      ports: 18, bodyWidthM: 0.443, bodyDepthM: 0.199,
      chassisAsset: 'chassis-mikrotik-ccr2116-12g-4splus',
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [router] }], links: [],
    });
    try {
      expect(countDrawable(chassisOf(built))).toBeLessThan(12);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(18);
    } finally { disposeScene(built); }
  });

  it('keeps the hEX desktop visual and five hit targets below twelve draw calls', () => {
    const router: DeviceDef = {
      id: 'hex', u: 1, h: 1, kind: 'switch', brand: 'MikroTik',
      model: 'hEX RB750Gr3', accent: 0x73766f, chassis: 0xe4e5e0,
      ports: 5, bodyWidthM: 0.113, bodyDepthM: 0.089, rackMounted: false,
      chassisAsset: 'chassis-mikrotik-hex-rb750gr3',
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [router] }], links: [],
    });
    try {
      expect(countDrawable(chassisOf(built))).toBeLessThan(12);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(5);
    } finally { disposeScene(built); }
  });

  it('keeps the blank-blade MA5800-X2 visual below ten draw calls', () => {
    const olt: DeviceDef = {
      id: 'ma5800-x2', u: 1, h: 2, kind: 'olt', brand: 'Huawei',
      model: 'SmartAX MA5800-X2', accent: 0x6f7478, chassis: 0x5f6468,
      ports: 0, bodyWidthM: 0.442, bodyDepthM: 0.2687,
      chassisAsset: 'chassis-huawei-ma5800-x2',
    };
    const built = buildScene({
      racks: [{ key: 'rack-a', enclosure: 'apc', devices: [olt] }], links: [],
    });
    try {
      const chassis = chassisOf(built);
      expect(countDrawable(chassis)).toBeLessThan(10);
      expect(built.root.getObjectByName('port-hit-instanced')).toBeFalsy();
    } finally { disposeScene(built); }
  });
});

/**
 * 3D-PERF-1: synthetic 1 000 / 5 000-device plants (60% Blender SKUs, 40% procedural, 40 devices per 42U rack).
 * Counts what a renderer would submit (visible drawables, instanced meshes once) - no WebGL. Founder budget:
 * <= 300 draw calls, <= 512 MB GPU textures, whatever the node count. Measured before this slice (same fixture,
 * same camera): 1 000 nodes 17 697 calls / 424 MB, 5 000 nodes 88 434 calls / 2 119 MB.
 */
describe('3D-PERF-1 scale budget (synthetic plants)', () => {
  beforeAll(loadPerfAssets, 120_000);
  const views = [['near (span 0.5)', 0.5], ['mid (span 1.1)', 1.1], ['whole site (span 40)', 40]] as const;
  it.each([1000, 5000])('%i devices stay within 300 draw calls and 512 MB textures at every zoom', (n) => {
    const built = buildScene(syntheticPlant(n));
    try {
      for (const [label, span] of views) {
        applyLod(built.registry, span, lodViewFor(span, 16 / 9, 0, 0.9));
        expect(countDrawCalls(built.root), `${n} @ ${label}`).toBeLessThanOrEqual(300);
        expect(gpuTextureBytes(built), `${n} @ ${label}`).toBeLessThan(512e6);
      }
    } finally { disposeScene(built); }
  }, 300_000);

  it('draw calls do not grow with the number of devices', () => {
    const counts = [1000, 5000].map((n) => {
      const built = buildScene(syntheticPlant(n));
      try {
        applyLod(built.registry, 0.5, lodViewFor(0.5, 16 / 9, 0, 0.9));
        return countDrawCalls(built.root);
      } finally { disposeScene(built); }
    });
    expect(counts[1]).toBeLessThanOrEqual(counts[0]! * 1.1);
  }, 300_000);

  it('a Blender SKU is one InstancedMesh per source mesh, never a clone per device', () => {
    const built = buildScene(syntheticPlant(300, ['chassis-tplink-omada-sg3428x']));
    try {
      const glb = built.registry.instancer.entries.filter((e) => e.sku).length;
      expect(glb).toBeGreaterThan(100);
      const inst: THREE.InstancedMesh[] = [];
      built.root.traverse((o) => { if (o.name.startsWith('chassis-instanced:')) inst.push(o as THREE.InstancedMesh); });
      expect(inst.length).toBeGreaterThan(0);
      expect(inst.length).toBeLessThan(10); // parts of ONE sku, not 100+ per-device meshes
      expect(inst.every((m) => m.count === glb)).toBe(true); // below the far span every device is `near`
      expect(inst[0]!.userData.instDev).toHaveLength(glb);
    } finally { disposeScene(built); }
  });

  it('large plants keep small scenes untouched and only cull when they are large', () => {
    const small = buildScene(syntheticPlant(78));
    const big = buildScene(syntheticPlant(1000));
    try {
      expect(small.registry.instancer.large).toBe(false);
      expect(big.registry.instancer.large).toBe(true);
      applyLod(small.registry, 0.5, lodViewFor(0.5, 16 / 9, 50, 0.9)); // view far away from everything
      expect(small.registry.instancer.entries.every((e) => e.level === 'near')).toBe(true);
      applyLod(big.registry, 0.5, lodViewFor(0.5, 16 / 9, 5000, 0.9));
      expect(big.registry.instancer.entries.every((e) => e.level === 'cull')).toBe(true);
    } finally { disposeScene(small); disposeScene(big); }
  }, 120_000);
});
