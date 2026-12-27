import { expect, it, vi } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { assetFamiliesForScene, buildScene, disposeScene, type BuildOptions, type DeviceDef, type PowerInletDef } from './rack3d';
import { invalidatePackAssetRegistry, loadAssetFamilies, loadBrandAssets } from './bootAssets';
import { loadModuleAssets } from './moduleAssets';
import { loadRackAssets } from './rackAssets';
import { devicePacksApi } from '@/api/client';

const read = async (u: string) => { const b = await readFile(path.resolve(__dirname, '../../../public', u.replace(/^\//, ''))); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer; };
const CELL = 0.02;
const ac = (slotId: string, side: 'A' | 'B', c20 = false, extra: Partial<PowerInletDef> = {}): PowerInletDef => ({ slotId, domain: 'ac', inletType: c20 ? 'iec-c20' : 'iec-c14', side, inferred: true, ...extra });
const dc = (slotId: string, side: 'A' | 'B'): PowerInletDef => ({ slotId, domain: 'dc', inletType: 'dc-ring-lug', side, inferred: true });
const dev = (id: string, u: number, h: number, kind: DeviceDef['kind'], more: Partial<DeviceDef>): DeviceDef => ({ id, u, h, kind, brand: 'T', model: id, accent: 0, chassis: 0x202020, ports: 0, ...more }) as DeviceDef;

/** The rack of the QA picture and its neighbours: a desk unit on a shelf with a wall adapter, supplies on either side, shallow above deep. */
const devices = (dcToo: boolean): DeviceDef[] => [
  dev('desk', 25, 1, 'server', { chassisAsset: 'chassis-actiontec-xg-99m', rackMounted: false, bodyDepthM: 0.11, bodyWidthM: 0.17, powerInlets: [ac('mains', 'A', false, { adapter: true })] }),
  dev('c9500', 23, 1, 'switch', { chassisAsset: 'chassis-cisco-c9500-32c', bodyDepthM: 0.5385, bodyWidthM: 0.4445, moduleMounts: [{ slotId: 'psu1', part: 'C9K-PWR-1600WAC-R' }, { slotId: 'psu2', part: 'C9K-PWR-1600WAC-R' }], powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }),
  dev('c9300', 21, 1, 'switch', { chassisAsset: 'chassis-cisco-c9300-48p-nm8x', bodyDepthM: 0.447, bodyWidthM: 0.445, moduleMounts: [{ slotId: 'psu1', part: 'PWR-C1-715WAC-P' }, { slotId: 'psu2', part: 'PWR-C1-715WAC-P' }], powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }),
  dev('r760', 17, 2, 'server', { chassisAsset: 'chassis-dell-r760', bodyDepthM: 0.77, bodyWidthM: 0.434, powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }),
  dev('plain', 14, 1, 'switch', { powerInlets: [ac('psu1', 'A'), ac('psu2', 'B')] }),
  dev('big', 11, 2, 'server', { powerInlets: [ac('psu1', 'A', true), ac('psu2', 'B', true)] }),
  ...(dcToo ? [dev('dcsw', 8, 1, 'switch', { bodyDepthM: 0.4, powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] }), dev('mx', 6, 1, 'switch', { chassisAsset: 'chassis-juniper-mx204', bodyDepthM: 0.47, powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] })] : []),
];

async function hits(enclosure: string, outletStandard: string, powerDomain: string, more: object[] = [], own = devices(powerDomain !== 'ac')): Promise<string[]> {
  const input = { racks: [{ key: 'A', enclosure, outletStandard, powerDomain, devices: own }, ...more], links: [], ...(more.length ? { floor: true, room: { width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items: [] } } : {}) } as unknown as BuildOptions;
  await loadAssetFamilies(assetFamiliesForScene(input as never), read);
  const built = buildScene(input);
  built.root.updateMatrixWorld(true);
  const grid = new Map<string, { p: THREE.Vector3; r: number; name: string }[]>(), at = (v: number) => Math.floor(v / CELL);
  const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr'));
  // the leads of a plant start inside it and leave through the foam strip in its back
  const hollow = Object.values(built.registry.devices).filter((d) => /netsure-7100|dps-2900b/.test(d.def.chassisAsset ?? '')).map((d) => ({ y: d.group.position.y + (d.def.h === 5 ? 0.0905 : 0.033), half: d.def.h === 5 ? 0.0185 : 0.009, x: built.registry.racks[d.rackKey]!.x, back: d.faceZ - d.def.bodyDepthM! - 0.01 }));
  for (const c of cords) {
    const n = Math.ceil(c.length / 0.004), pts = c.curve.getSpacedPoints(n);
    pts.forEach((p, i) => {
      const run = Math.min(i, n - i) * (c.length / n);
      if (hollow.some((u) => p.z > u.back && Math.abs(p.x - u.x) < 0.212 && Math.abs(p.y - u.y) < u.half)) return;
      if (run < 0.03) return; // inside its own plug
      const k = `${at(p.x)},${at(p.y)},${at(p.z)}`;
      grid.set(k, [...(grid.get(k) ?? []), { p, r: c.radiusM, name: c.meta.name }]);
    });
  }
  const where = new Map<string, THREE.Vector3>(), found = new Map<string, number>(), t = new THREE.Triangle(), near = new THREE.Vector3(), m = new THREE.Matrix4();
  built.root.traverse((o) => {
    const mesh = o as THREE.InstancedMesh;
    if (!mesh.isMesh || /power-cords|plug|strap|cable|lug|hit-instanced|lod-far|floor|tile|tie|brush/i.test(mesh.name) || (mesh.material as THREE.Material).visible === false) return;
    for (let up: THREE.Object3D | null = mesh; up; up = up.parent) if (/door/i.test(up.name)) return;
    const pos = mesh.geometry.getAttribute('position'), ix = mesh.geometry.index, n = (ix ? ix.count : pos.count) / 3;
    for (let u = 0; u < (mesh.isInstancedMesh ? mesh.count : 1); u++) {
      if (mesh.isInstancedMesh) { mesh.getMatrixAt(u, m); m.premultiply(mesh.matrixWorld); } else m.copy(mesh.matrixWorld);
      for (let f = 0; f < n; f++) {
        [t.a, t.b, t.c].forEach((v, k) => v.fromBufferAttribute(pos, ix ? ix.getX(f * 3 + k) : f * 3 + k).applyMatrix4(m));
        if (mesh.name === 'shell__main' && Math.max(t.a.y, t.b.y, t.c.y) < 0.06) continue; if (mesh.name === 'shell__dark' && Math.min(t.a.y, t.b.y, t.c.y) > 1.95) continue; // the base and the roof have cable openings with a brush there
        const box = new THREE.Box3().setFromPoints([t.a, t.b, t.c]).expandByScalar(0.003);
        for (let x = at(box.min.x); x <= at(box.max.x); x++) for (let y = at(box.min.y); y <= at(box.max.y); y++) for (let z = at(box.min.z); z <= at(box.max.z); z++) {
          for (const s of grid.get(`${x},${y},${z}`) ?? []) if (box.containsPoint(s.p) && t.closestPointToPoint(s.p, near).distanceTo(s.p) < s.r * 0.5) { const k = `${s.name} > ${mesh.name || mesh.parent?.name}`; found.set(k, (found.get(k) ?? 0) + 1); where.set(k, s.p); }
        }
      }
    }
  });
  // two cords may touch, never share the same place: a jacket gives a little, measured by the thinner of the two (a thin cord would vanish in a thick one)
  const lines = cords.map((c) => ({ c, pts: c.curve.getSpacedPoints(Math.ceil(c.length / 0.003)) }));
  lines.forEach(({ c, pts }, i) => lines.slice(i + 1).forEach((o) => {
    const inside = pts.filter((p, k) => k > 10 && k < pts.length - 10 && o.pts.some((q, j) => j > 10 && j < o.pts.length - 10 && Math.abs(p.y - q.y) < 0.03 && p.distanceTo(q) < c.radiusM + o.c.radiusM - Math.min(c.radiusM, o.c.radiusM) * 0.5));
    if (inside.length) { found.set(`${c.meta.name} x ${o.c.meta.name}`, inside.length); where.set(`${c.meta.name} x ${o.c.meta.name}`, inside[0]!); }
  }));
  // cables tied together leave no gap: a mains cord that slips between two of them, touching neither, is as wrong as one that goes through
  const tied = lines.filter((l) => l.c.mediaKey.startsWith('pwrDC')), mains = lines.filter((l) => !l.c.mediaKey.startsWith('pwrDC') && !l.c.mediaKey.startsWith('pwrBat') && l.c.mediaKey !== 'pwrPE');
  for (const rack of Object.values(built.registry.racks)) for (const sx of [-1, 1]) for (let y = 0.2; y < rack.h * 0.86; y += 0.01) {
    const here = tied.flatMap(({ pts }) => { const i = pts.findIndex((p, k) => pts[k + 1] && (p.y - y) * (pts[k + 1]!.y - y) <= 0 && sx * (p.x - rack.x) > 0.15 && sx * (p.x - rack.x) < 0.27 && p.z < 0); return i < 0 ? [] : [pts[i]!]; });
    if (here.length < 2) continue;
    const box = new THREE.Box2().setFromPoints(here.map((p) => new THREE.Vector2(p.x, p.z)));
    for (const m of mains) for (const p of m.pts) if (Math.abs(p.y - y) < 0.005 && box.containsPoint(new THREE.Vector2(p.x, p.z))) { found.set(`${m.c.meta.name} between tied DC cables`, (found.get(`${m.c.meta.name} between tied DC cables`) ?? 0) + 1); where.set(`${m.c.meta.name} between tied DC cables`, p); }
  }
  disposeScene(built);
  return [...found].map(([k, v]) => `${enclosure}/${outletStandard}/${powerDomain}: ${k} (${v}${where.has(k) ? ` near ${where.get(k)!.toArray().map((n) => n.toFixed(3)).join(' ')}` : ''})`);
}

it('no power cord goes through a device, a shelf, a power strip, a distribution panel or another cord', async () => {
  const pack = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...pack, enabled: true }]);
  invalidatePackAssetRegistry();
  await loadRackAssets(['apc', 'rittal'], read);
  await loadBrandAssets(['chassis-actiontec-xg-99m', 'chassis-cisco-c9500-32c', 'chassis-cisco-c9300-48p-nm8x', 'chassis-dell-r760', 'chassis-juniper-mx204'] as never, read);
  await loadModuleAssets(['PWR-C1-715WAC-P', 'C9K-PWR-1600WAC-R', 'C9K-PWR-1600WDC-R'], read);
  const all: string[] = [];
  for (const domain of ['ac', 'mixed', 'dc']) for (const outlets of ['iec', 'cee7', 'nema5', 'bs1363']) all.push(...await hits('apc', outlets, domain));
  all.push(...await hits('rittal', 'cee7', 'mixed'));
  // fed from the rectifier in the rack beside it, below the floor
  const plant = { key: 'P', enclosure: 'apc', powerDomain: 'dc', devices: [dev('rect', 20, 5, 'rectifier', { chassisAsset: 'chassis-vertiv-netsure-7100-17k5', bodyDepthM: 0.442 }), dev('below', 14, 2, 'server', { bodyDepthM: 0.7 })] };
  for (const domain of ['mixed', 'dc']) all.push(...await hits('apc', 'iec', domain, [plant]));
  // the rack of Surya's picture, 27 Dec 2026: a wall adapter whose thin cord crosses the feeders, and a switch with two DC supplies on one side
  const user = [devices(false)[0]!, { ...devices(false)[1]!, moduleMounts: [{ slotId: 'psu1', part: 'C9K-PWR-1600WDC-R' }, { slotId: 'psu2', part: 'C9K-PWR-1600WDC-R' }], powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] }];
  all.push(...await hits('apc', 'cee7', 'mixed', [plant], user));
  // a plant of its own in the rack: rectifier, distribution unit, two batteries and a load, with and without a distribution unit between them
  for (const asset of ['chassis-vertiv-netsure-7100-17k5', 'chassis-delta-dps-2900b-48-3'] as const) for (const unit of [true, false]) {
    const h = asset.includes('vertiv') ? 5 : 2;
    all.push(...await hits('apc', 'iec', 'dc', [], [dev('rect', 24, h, 'rectifier', { chassisAsset: asset, bodyDepthM: h > 2 ? 0.442 : 0.323, powerInlets: [] }), ...(unit ? [dev('dcdu', 22, 1, 'switch', { chassisAsset: 'chassis-huawei-dcdu-12b', bodyDepthM: 0.065, powerInlets: [] })] : []),
      ...[12, 10].map((u) => dev(`bat${u}`, u, 2, 'switch', { chassisAsset: 'chassis-pylontech-us2000c', bodyDepthM: 0.41, powerInlets: [] })), dev('load', 30, 1, 'switch', { bodyDepthM: 0.4, powerInlets: [dc('psu1', 'A'), dc('psu2', 'B')] })]).then((l) => l.map((x) => `${h}U ${unit} ${x}`)));
  }
  expect(all.join('\n')).toBe('');
}, 120_000);
