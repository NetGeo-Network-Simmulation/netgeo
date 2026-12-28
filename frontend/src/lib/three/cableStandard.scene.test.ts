import { beforeAll, describe, expect, it, vi } from 'vitest';
import { readFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import { assetFamiliesForScene, buildScene, disposeScene, type BuildOptions, type DeviceDef, type PowerInletDef, type RackBay } from './rack3d';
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
  await loadRackAssets(['apc'], read);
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
    const racks = Array.from({ length: rack + 1 }, (_, i) => ({ id: `r${i}`, name: `R${i}`, project_id: 'p', site_id: null, ru_height: 42, power_domain: 'mixed', enclosure_profile: 'apc' }));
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
