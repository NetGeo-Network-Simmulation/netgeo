import { expect, it } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { applyBreakers, assetFamiliesForScene, buildScene, disposeScene, type BuildOptions, type DeviceDef, type PowerInletDef } from './rack3d';
import { loadAssetFamilies } from './bootAssets';

const read = async (u: string) => { const b = await readFile(path.resolve(__dirname, '../../../public', u.replace(/^\//, ''))); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer; };
const dc = (slotId: string, side: 'A' | 'B'): PowerInletDef => ({ slotId, domain: 'dc', inletType: 'dc-ring-lug', side, inferred: true });
const dev = (id: string, u: number, h: number, more: Partial<DeviceDef>): DeviceDef => ({ id, u, h, kind: 'switch', brand: 'T', model: id, accent: 0, chassis: 0x202020, ports: 0, powerInlets: [], ...more }) as DeviceDef;
const RECT = 'chassis-vertiv-netsure-7100-17k5', UNIT = 'chassis-huawei-dcdu-12b', CELLS = 'chassis-pylontech-us2000c';
const load = dev('sw', 30, 1, { powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] });

async function scene(racks: object[], floor = false) {
  const input = { racks, links: [], ...(floor ? { floor: true, room: { width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items: [] } } : {}) } as unknown as BuildOptions;
  await loadAssetFamilies(assetFamiliesForScene(input as never), read);
  return buildScene(input);
}
const count = (list: readonly { circuit: string; on: boolean }[]) => list.reduce<Record<string, number>>((m, b) => { const k = b.circuit.startsWith('spare:') ? 'spare' : b.circuit; m[k] = (m[k] ?? 0) + 1; return m; }, {});

it('every breaker of a plant knows what it feeds; the ones without a cable are spare and off', async () => {
  const built = await scene([{ key: 'A', enclosure: 'apc', powerDomain: 'dc', devices: [dev('rect', 24, 5, { chassisAsset: RECT, bodyDepthM: 0.442 }), dev('dcdu', 22, 1, { chassisAsset: UNIT, bodyDepthM: 0.065 }), dev('bat', 10, 2, { chassisAsset: CELLS, bodyDepthM: 0.41 }), load] }]);
  const { breakers } = built.registry, of = (id: string) => breakers.filter((b) => b.dev === id);
  expect(count(of('rect'))).toEqual({ 'node:dcdu': 4, 'battery:rect': 4, spare: 25 }); // thick cables sit on four poles
  expect(count(of('dcdu'))).toEqual({ 'load:sw:psu1': 1, 'load:sw:psu2': 1, spare: 8 });
  expect(breakers.every((b) => b.on === !b.circuit.startsWith('spare:'))).toBe(true);
  expect(of('rect').map((b) => b.no).sort((a, b) => a - b)).toEqual(Array.from({ length: 33 }, (_, i) => i + 1));

  const at = (circuit: string) => { const m = new THREE.Matrix4(), b = breakers.find((q) => q.circuit === circuit)!; b.mesh!.getMatrixAt(b.at, m); return new THREE.Vector3(0, -0.012, 0).applyMatrix4(m).sub(b.pos); }; // tip of the handle
  const up = at('node:dcdu');
  expect(up.y).toBeGreaterThan(0.004);
  expect(up.z).toBeGreaterThan(0.008); // it stands out of the front
  expect(applyBreakers(built.registry, () => ({ 'node:dcdu': false }))).toBe(true);
  expect(at('node:dcdu').y).toBeLessThan(-0.004);
  expect(breakers.filter((b) => b.circuit === 'node:dcdu' && !b.on)).toHaveLength(4);
  expect(applyBreakers(built.registry, () => ({ 'node:dcdu': false }))).toBe(false);
  disposeScene(built);
}, 30_000);

it('a rack fed from another one has a breaker for each load and one at the rectifier for each side', async () => {
  const built = await scene([{ key: 'A', enclosure: 'apc', powerDomain: 'dc', devices: [load] }, { key: 'P', enclosure: 'apc', powerDomain: 'dc', devices: [dev('rect', 20, 5, { chassisAsset: RECT, bodyDepthM: 0.442 })] }], true);
  const of = (rack: string) => built.registry.breakers.filter((b) => b.rack === rack);
  expect(count(of('P'))).toEqual({ 'rack:A:A': 4, 'rack:A:B': 4, spare: 25 });
  expect(count(of('A'))).toEqual({ 'load:sw:psu1': 1, 'load:sw:psu2': 1, spare: 18 });
  const lever = of('A')[0]!, tip = new THREE.Vector3(0, -0.012, 0).applyQuaternion(lever.rest);
  expect(tip.z).toBeLessThan(-0.011); // these face the rear door
  disposeScene(built);
}, 30_000);

it('the handles of the Delta shelf lie on their side: right is on', async () => {
  const built = await scene([{ key: 'A', enclosure: 'apc', powerDomain: 'dc', devices: [dev('rect', 24, 2, { chassisAsset: 'chassis-delta-dps-2900b-48-3', bodyDepthM: 0.323 }), load] }]);
  expect(count(built.registry.breakers)).toEqual({ 'load:sw:psu1': 1, 'load:sw:psu2': 1, spare: 4 });
  const m = new THREE.Matrix4();
  for (const b of built.registry.breakers) { b.mesh!.getMatrixAt(b.at, m); expect(Math.sign(new THREE.Vector3(0, -0.012, 0).applyMatrix4(m).x - b.pos.x)).toBe(b.on ? 1 : -1); }
  disposeScene(built);
}, 30_000);
