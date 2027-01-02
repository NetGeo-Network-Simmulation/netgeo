import { beforeAll, describe, expect, it, vi } from 'vitest';
import { readFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { assetFamiliesForScene, buildScene, disposeScene, type BuildOptions, type DeviceDef, type PowerInletDef, type RackBay } from './rack3d';
import { deepestOverlap, type SolidCable } from './cableContact';
import { ROUTE, cableFaults, routeOf } from './cableStandard';
import { adaptTopology } from './plantAdapter';
import { invalidatePackAssetRegistry, loadAssetFamilies, loadBrandAssets } from './bootAssets';
import { loadModuleAssets } from './moduleAssets';
import { loadRackAssets } from './rackAssets';
import { devicePacksApi, type DeviceType as CatalogEntry, type ModuleType } from '@/api/client';
import type { Topology } from '@/api/types';

/** The gate of cableStandard.ts: every cable of every kind of rack, for every device in the catalogue, new ones included. */
const PACKS = path.resolve(__dirname, '../../../../network/devices/packs');
const read = async (u: string) => { const b = await readFile(path.resolve(__dirname, '../../../public', u.replace(/^\//, ''))); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer; };
const json = async (...p: string[]) => JSON.parse(await readFile(path.join(PACKS, ...p), 'utf8').catch(() => 'null'));
const types = new Map<string, CatalogEntry>(), modules = new Map<string, ModuleType>();

beforeAll(async () => {
  const manifests: unknown[] = [];
  for (const pack of (await readdir(PACKS, { withFileTypes: true })).filter((d) => d.isDirectory()).map((d) => d.name)) {
    const list = async (dir: string) => (await Promise.all((await readdir(path.join(PACKS, pack, dir)).catch(() => [] as string[])).filter((f) => f.endsWith('.json')).map((f) => json(pack, dir, f)))).flatMap((d) => (Array.isArray(d) ? d : Object.values(d).find(Array.isArray) ?? []));
    for (const d of await list('devices')) types.set(`${pack}:${d.id}`, { ...d, id: `${pack}:${d.id}`, name: d.display_name });
    for (const m of [...await list('modules'), ...(pack === 'modules' ? await list('.') : [])]) if (m.part && !modules.has(m.part)) modules.set(m.part, m);
    manifests.push({ ...await json(pack, 'manifest.json'), enabled: true });
  }
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue(manifests as never);
  invalidatePackAssetRegistry();
  await loadRackAssets(['apc', 'apc-wide', 'apc-open4'], read);
}, 60_000);

/** The real scene of these racks, and what is wrong with its cables. */
async function faults(input: Partial<BuildOptions>): Promise<string[]> {
  const opts = { links: [], ...input } as BuildOptions, devices = opts.racks.flatMap((r) => r.devices);
  await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(devices.flatMap((d) => d.chassisAsset ?? []), read), loadModuleAssets(devices.flatMap((d) => d.moduleMounts?.map((m) => m.part) ?? []), read)]);
  const built = buildScene(opts), out = built.registry.cables.flatMap((c) => cableFaults(c).map((f) => `${c.meta.name} (${c.mediaKey}): ${f.rule} ${f.value.toFixed(3)}, limit ${f.limit.toFixed(3)}, at ${f.p.toArray().map((v) => v.toFixed(2)).join(' ')}`));
  for (const c of built.registry.cables) { // RULE 5, for what has both ends in one rack
    const a = c.curve.getPointAt(0), b = c.curve.getPointAt(1), rack = Object.values(built.registry.racks).find((r) => [a, b].every((p) => Math.abs(p.x - r.x) < 0.3));
    if (!rack || c.loose) continue;
    const { hang, detour } = routeOf(c.curve, rack.x), power = c.mediaKey.startsWith('pwr');
    if (hang > ROUTE.hang) out.push(`${c.meta.name} (${c.mediaKey}): hangs ${hang.toFixed(2)} m into the rack`);
    // the link of a plant starts deep inside its front; a patch cord that uses up its stock length is folded into a manager on purpose
    if (detour > ROUTE.detour && !/^plant-/.test(c.meta.name) && (power || c.stockLengthM! - c.length > 0.15)) out.push(`${c.meta.name} (${c.mediaKey}): ${detour.toFixed(2)} m longer than the way needs`);
  }
  expect(built.registry.cables.length).toBeGreaterThan(0);
  disposeScene(built);
  return out;
}

describe('every device of the catalogue', () => {
  const GROUPS = 6;
  it.each(Array.from({ length: GROUPS }, (_, i) => i))('group %i is cabled by the standard', async (group) => {
    const racked = [...types.values()].filter((e) => Number(e.physical?.ru ?? 0) >= 1 && !/^rectifier|dc-pdu|battery/.test(e.power_source?.kind ?? '')).filter((_, i) => i % GROUPS === group);
    // one above the other with a free unit between them, as many racks as it takes
    let rack = 0, u = 1;
    const nodes = racked.map((e, i) => {
      const h = Number(e.physical!.ru);
      if (u + h > 41) { rack++; u = 1; }
      const at = u;
      u += h + 1;
      return { id: `n${i}`, name: e.id, kind: 'switch', nos: 'generic', device_type_id: e.id, rack_id: `r${rack}`, ru_start: at, ru_span: h, interfaces: [], installed_modules: null };
    });
    const racks = Array.from({ length: rack + 1 }, (_, i) => ({ id: `r${i}`, name: `R${i}`, project_id: 'p', site_id: null, ru_height: 42, power_domain: 'mixed',
      // NVIDIA asks for a rack of 600 x 1200 mm at least for a DGX H100 (897 mm deep); the others go into the common 1070 mm one
      enclosure_profile: nodes.some((n) => n.rack_id === `r${i}` && Number(types.get(n.device_type_id)?.physical?.depth_mm ?? 0) > 890) ? 'vertiv-wide' : 'apc' }));
    const found: string[] = [];
    for (const [i, r] of racks.entries()) {
      const a = adaptTopology({ nodes, racks, links: [], cables: [], sites: [] } as unknown as Topology, [r.id], types, modules)!;
      if (!a.racks[0]!.devices.some((d) => d.powerInlets?.length)) continue;
      const names = new Map(nodes.map((n) => [n.id, n.name]));
      found.push(...(await faults({ racks: a.racks.map((b) => ({ ...b, outletStandard: (['iec', 'cee7'] as const)[(group + i) % 2] })) })).map((f) => f.replace(/^power-(n\d+)/, (_, id: string) => names.get(id) ?? id)));
    }
    expect(found).toEqual([]);
  }, 60_000);
});

const ac = (slotId: string, side: 'A' | 'B'): PowerInletDef => ({ slotId, domain: 'ac', inletType: 'iec-c14', side, inferred: true });
const dc = (slotId: string, side: 'A' | 'B'): PowerInletDef => ({ slotId, domain: 'dc', inletType: 'dc-ring-lug', side, inferred: true });
const dev = (id: string, u: number, h: number, kind: DeviceDef['kind'], more: Partial<DeviceDef>): DeviceDef => ({ id, u, h, kind, brand: 'T', model: id, accent: 0, chassis: 0x202020, ports: 0, ...more }) as DeviceDef;
const NETSURE = 'chassis-vertiv-netsure-7100-17k5', DELTA = 'chassis-delta-dps-2900b-48-3';
const plant = (rect: DeviceDef['chassisAsset'], unit: boolean, load = 30): DeviceDef[] => [
  dev('rect', 24, rect === NETSURE ? 5 : 2, 'rectifier', { chassisAsset: rect, bodyDepthM: rect === NETSURE ? 0.442 : 0.323, powerInlets: [] }),
  ...(unit ? [dev('dcdu', 22, 1, 'switch', { chassisAsset: 'chassis-huawei-dcdu-12b', bodyDepthM: 0.065, powerInlets: [] })] : []),
  ...[12, 10].map((u) => dev(`bat${u}`, u, 2, 'switch', { chassisAsset: 'chassis-pylontech-us2000c', bodyDepthM: 0.41, powerInlets: [] })),
  dev('load', load, 1, 'switch', { bodyDepthM: 0.4, powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] }),
];
const net: DeviceDef[] = [
  dev('m1', 39, 1, 'duct', { chassisAsset: 'chassis-panduit-wmpfse' }), dev('sw', 38, 1, 'switch', { chassisAsset: 'chassis-cisco-c9300-48p-nm8x', ports: 48, ptype: 'rj45', bodyDepthM: 0.447, powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }), dev('m2', 36, 1, 'duct', { chassisAsset: 'chassis-panduit-wmpfse' }),
  dev('sw2', 33, 1, 'switch', { ports: 48, ptype: 'rj45', powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }), dev('srv', 20, 2, 'server', { ports: 4, ptype: 'rj45', powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }),
  dev('dcsw', 8, 1, 'switch', { bodyDepthM: 0.4, powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] }), dev('dcsw2', 14, 1, 'switch', { bodyDepthM: 0.3, powerInlets: [dc('psu1', 'A')] }),
];
const bay = (key: string, devices: DeviceDef[], powerDomain: RackBay['powerDomain']): RackBay => ({ key, enclosure: 'apc', devices, powerDomain });
const room = { floor: true, room: { width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items: [] } };
const patch = (a: number, to: string, b: number, m = 'cat6a', cable?: object) => ({ a: ['sw', a], b: [to, b], m, live: false, cable });

describe('every way of feeding a rack', () => {
  it.each<[string, Partial<BuildOptions>]>([
    ['patch cords, loose ones too, beside a rack with a plant', { racks: [bay('A', net, 'mixed'), bay('P', plant(NETSURE, true), 'dc')], ...room,
      links: [...[0, 1, 5, 11, 12, 17, 23, 30, 38, 46].map((k, i) => patch(k, 'sw2', k, i === 7 ? 'os2' : 'cat6a')), ...[2, 3, 20].map((k, i) => patch(k, 'srv', i)), ...[7, 8].map((k) => patch(k, 'sw2', k, 'cat6a', { dressing: 'loose' }))] as BuildOptions['links'] }],
    ...([NETSURE, DELTA] as const).flatMap((r) => [true, false].flatMap((unit) => [30, 40, 5].map((u): [string, Partial<BuildOptions>] => [`${r}, ${unit ? 'with' : 'without'} a distribution unit, load in unit ${u}`, { racks: [bay('P', plant(r, unit, u), 'dc')] }]))),
  ])('%s', async (_, input) => { expect(await faults(input)).toEqual([]); }, 30_000);
});

describe('runs along the side of the rack', () => {
  it('to the back of a unit are tied to the side all the way', async () => {
    const opts = { racks: [bay('A', net, 'ac')], links: [2, 3, 20].map((k, i) => patch(k, 'srv', i)) } as unknown as BuildOptions;
    await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(net.flatMap((d) => d.chassisAsset ?? []), read)]);
    const built = buildScene(opts), rack = built.registry.racks.A!, ties: THREE.Vector3[] = [], at = new THREE.Matrix4();
    built.root.traverse((o) => { if (o.name === 'cable-straps-instanced') for (let i = 0; i < (o as THREE.InstancedMesh).count; i++) { (o as THREE.InstancedMesh).getMatrixAt(i, at); ties.push(new THREE.Vector3().setFromMatrixPosition(at)); } });
    for (const c of built.registry.cables.filter((q) => !q.mediaKey.startsWith('pwr'))) {
      const zs = c.curve.getSpacedPoints(Math.round(c.length / 0.005)).filter((q) => Math.abs(q.x - rack.x) > 0.2475 && ties.some((t) => t.distanceTo(q) < 0.035)).map((q) => q.z);
      expect(Math.max(...zs) - Math.min(...zs), c.meta.name).toBeGreaterThan(0.35);
    }
    disposeScene(built);
  }, 30_000);
  const unit = (id: string, u: number): DeviceDef => dev(id, u, 1, 'switch', { chassisAsset: 'chassis-mikrotik-crs326-24s-2q', ports: 24, ptype: 'sfp28', powerInlets: [] });
  it.each([12, 42])('are tied to the post and slope into the manager, %i units', async (ru) => {
    const up = ru - 12, opts = { racks: [{ ...bay('A', [unit('sw', up + 8), dev('mid', up + 6, 1, 'switch', { powerInlets: [] }), unit('sw2', up + 4), unit('low', 1)], 'ac'), ruHeight: ru }],
      links: [patch(8, 'sw2', 8, 'om4'), patch(9, 'sw2', 9, 'os2'), patch(0, 'low', 0, 'os2'), patch(3, 'low', 3, 'cat6a')] } as unknown as BuildOptions;
    await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(['chassis-mikrotik-crs326-24s-2q'] as never, read)]);
    const built = buildScene(opts), rack = built.registry.racks.A!, ties: THREE.Vector3[] = [], at = new THREE.Matrix4();
    built.root.traverse((o) => { if (o.name === 'cable-straps-instanced') for (let i = 0; i < (o as THREE.InstancedMesh).count; i++) { (o as THREE.InstancedMesh).getMatrixAt(i, at); ties.push(new THREE.Vector3().setFromMatrixPosition(at)); } });
    expect(built.registry.cables).toHaveLength(4);
    for (const c of built.registry.cables) {
      const p = c.curve.getSpacedPoints(Math.round(c.length / 0.005)), beside = p.filter((q) => Math.abs(q.x - rack.x) > 0.2475);
      const upright = beside.filter((q, i) => { const o = beside[i + 1]; return o && Math.abs(o.y - q.y) > 3 * Math.hypot(o.x - q.x, o.z - q.z); });
      expect(upright.length, c.meta.name).toBeGreaterThan(3);
      const ys = upright.map((q) => q.y).sort((a, b) => a - b), held = ties.filter((t) => upright.some((q) => q.distanceTo(t) < 0.035)).map((t) => t.y).sort((a, b) => a - b), marks = [ys[0]!, ...held, ys.at(-1)!];
      expect(held.length, c.meta.name).toBeGreaterThan(0);
      for (let i = 1; i < marks.length; i++) expect(marks[i]! - marks[i - 1]!, `${c.meta.name} hangs free from ${marks[i - 1]}`).toBeLessThan(0.36);
      // it never goes level to the back of the manager to turn a corner there
      let level = 0;
      for (const [i, q] of beside.entries()) { const o = beside[i + 1]; if (o && Math.abs(o.z - q.z) > 0.0045 && Math.abs(o.y - q.y) < 0.00025) level += 0.005; }
      expect(level, c.meta.name).toBeLessThan(0.05);
    }
    disposeScene(built);
  }, 30_000);
});

it('a desk unit taller than its space stands on its shelf, not through it', async () => {
  const opts = { racks: [bay('A', [dev('ap', 9, 1, 'switch', { chassisAsset: 'chassis-ruckus-r770', rackMounted: false, powerInlets: [] })], 'ac')], links: [] } as unknown as BuildOptions;
  await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(['chassis-ruckus-r770'] as never, read)]);
  const built = buildScene(opts), shelf = built.root.getObjectByName('desk-shelf')!, plate = new THREE.Box3().setFromObject(shelf).min.y;
  expect(built.registry.devices.ap!.group.getWorldPosition(new THREE.Vector3()).y - 0.059 / 2).toBeCloseTo(plate + 0.002, 3);
  disposeScene(built);
});

describe('other kinds of rack', () => {
  const links = [...[0, 1, 5, 11, 12, 17, 23, 30, 38, 46].map((k, i) => patch(k, 'sw2', k, i === 7 ? 'os2' : 'cat6a')), ...[2, 3, 20].map((k, i) => patch(k, 'srv', i))] as unknown as BuildOptions['links'];
  it.each(['apc-wide', 'apc-open4'])('%s is cabled by the standard', async (enclosure) => {
    expect(await faults({ racks: [{ ...bay('A', net.filter((d) => !/^dc/.test(d.id)), 'ac'), enclosure }], links })).toEqual([]);
  }, 60_000);
});

it('cables to the ceiling climb a ladder, run clear above the ceiling in hooks and keep a loop, from one row of racks or two', async () => {
  const mounts = [[-3, -2], [3, -2], [-3, 2.2], [3, 2.2]].map(([x, z], i) => ({ id: `ap${i}`, on: 'ceiling', x, z, turn: 0, up: 3 }));
  const sw = (id: string) => dev(id, 20, 1, 'switch', { ports: 24, ptype: 'rj45', powerInlets: [] });
  for (const rows of [undefined, [{ id: 'r0', z: 1, turn: 0 }, { id: 'r1', z: -1, turn: 180 }]]) {
    const racks = [bay('A', [sw('sw')], 'ac'), bay('B', [sw('sw2')], 'ac')].map((b, i) => (rows ? { ...b, row: `r${i}` } : b));
    const links = mounts.map((m, i) => ({ ...patch(3 + i, m.id, 0), a: [i % 2 ? 'sw2' : 'sw', 3 + i] }));
    const opts = { racks, floor: true, room: { width_m: 9, depth_m: 7, height_m: 3, walls: true, items: [], mounts, ...(rows && { rows }) },
      mounted: mounts.map((m) => ({ id: m.id, name: m.id, chassisAsset: 'chassis-ruckus-r770' })), links } as unknown as BuildOptions;
    await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(['chassis-ruckus-r770'] as never, read)]);
    const built = buildScene(opts), cables = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
    expect(cables).toHaveLength(4);
    expect(built.root.getObjectByName('ceiling-hooks')).toBeTruthy();
    const laid: SolidCable[] = [];
    for (const [i, c] of cables.entries()) {
      c.mesh.updateWorldMatrix(true, false);
      const pts = c.curve.getSpacedPoints(Math.ceil(c.curve.getLength() / 0.01)).map((p) => p.applyMatrix4(c.mesh.matrixWorld)), m = mounts[i]!;
      laid.push({ curve: new THREE.CatmullRomCurve3(pts), radiusM: 0.0037 });
      expect(cableFaults({ curve: c.curve, mediaKey: c.mediaKey, minBendM: 0.029 }).filter((f) => f.rule === 'bend')).toEqual([]);
      const end = pts[pts.length - 1]!;
      expect(Math.hypot(end.x - m.x!, end.z - m.z!), m.id).toBeLessThan(0.02);
      expect(end.y).toBeCloseTo(3, 1);
      // wherever it runs level above the ceiling it is clear of it, but for the last half metre
      const level = pts.filter((p, k) => p.y > 3 && k && Math.abs(p.y - pts[k - 1]!.y) < 0.002 && Math.hypot(p.x - m.x!, p.z - m.z!) > 0.5);
      expect(Math.min(...level.map((p) => p.y))).toBeGreaterThan(3.145);
      expect(level.length * 0.01).toBeGreaterThan(2);
    }
    expect(deepestOverlap(laid).depth).toBeLessThan(0.0015);
    disposeScene(built);
  }
}, 40_000);

it('an access point on the ceiling faces down, one on a wall faces into the room, and both get their cable from the rack', async () => {
  const mounts = [{ id: 'up', on: 'ceiling', x: 1.5, z: 1.2, turn: 0, up: 2.7 }, { id: 'side', on: 'wall', x: -3, z: 0.5, turn: 90, up: 1.5 }] as const;
  const opts = { racks: [bay('A', [dev('sw', 20, 1, 'switch', { ports: 24, ptype: 'rj45', powerInlets: [] })], 'ac')], floor: true, room: { width_m: 6, depth_m: 4.8, height_m: 2.7, walls: true, items: [], mounts },
    mounted: mounts.map((m) => ({ id: m.id, name: m.id, chassisAsset: 'chassis-ruckus-r770' })), links: [patch(3, 'up', 0), patch(20, 'side', 0)] } as unknown as BuildOptions;
  await Promise.all([loadAssetFamilies(assetFamiliesForScene(opts), read), loadBrandAssets(['chassis-ruckus-r770'] as never, read)]);
  const built = buildScene(opts), face = (id: string) => { const o = built.root.getObjectByName(`room-mount-${id}`)!; return { y: new THREE.Vector3(0, 1, 0).applyQuaternion(o.quaternion).round().toArray().map((v) => v + 0), box: new THREE.Box3().setFromObject(o) }; };
  expect(face('up').y).toEqual([0, -1, 0]);
  expect(face('up').box.max.y).toBeCloseTo(2.7, 2);
  expect(face('side').y).toEqual([1, 0, 0]);
  expect(face('side').box.min.x).toBeCloseTo(-3, 2);
  const ends = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr')).map((c) => [c.curve.getPointAt(0), c.curve.getPointAt(1)].sort((a, b) => Math.hypot(b.x, b.z) - Math.hypot(a.x, a.z))[0]!);
  expect(ends).toHaveLength(2);
  expect(ends[0]!.distanceTo(new THREE.Vector3(1.5, 2.7, 1.2))).toBeLessThan(0.02);
  expect(Math.abs(ends[1]!.x + 3)).toBeLessThan(0.03);
  expect(Math.abs(ends[1]!.y - 1.6)).toBeLessThan(0.05);
  disposeScene(built);
}, 30_000);
