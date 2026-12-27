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

async function hits(enclosure: string, outletStandard: string, powerDomain: string): Promise<string[]> {
  const input = { racks: [{ key: 'A', enclosure, outletStandard, powerDomain, devices: devices(powerDomain !== 'ac') }], links: [] } as unknown as BuildOptions;
  await loadAssetFamilies(assetFamiliesForScene(input as never), read);
  const built = buildScene(input);
  built.root.updateMatrixWorld(true);
  const grid = new Map<string, { p: THREE.Vector3; r: number; name: string }[]>(), at = (v: number) => Math.floor(v / CELL);
  const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr'));
  for (const c of cords) {
    const n = Math.ceil(c.length / 0.004), pts = c.curve.getSpacedPoints(n);
    pts.forEach((p, i) => {
      const run = Math.min(i, n - i) * (c.length / n);
      if (run < 0.03) return; // inside its own plug
      const k = `${at(p.x)},${at(p.y)},${at(p.z)}`;
      grid.set(k, [...(grid.get(k) ?? []), { p, r: c.radiusM, name: c.meta.name }]);
    });
  }
  const where = new Map<string, THREE.Vector3>(), found = new Map<string, number>(), t = new THREE.Triangle(), near = new THREE.Vector3(), m = new THREE.Matrix4();
  built.root.traverse((o) => {
    const mesh = o as THREE.InstancedMesh;
    if (!mesh.isMesh || /power-cords|plug|strap|cable|lug|hit-instanced|lod-far|floor|tile|tie/i.test(mesh.name) || (mesh.material as THREE.Material).visible === false) return;
    for (let up: THREE.Object3D | null = mesh; up; up = up.parent) if (/door/i.test(up.name)) return;
    const pos = mesh.geometry.getAttribute('position'), ix = mesh.geometry.index, n = (ix ? ix.count : pos.count) / 3;
    for (let u = 0; u < (mesh.isInstancedMesh ? mesh.count : 1); u++) {
      if (mesh.isInstancedMesh) { mesh.getMatrixAt(u, m); m.premultiply(mesh.matrixWorld); } else m.copy(mesh.matrixWorld);
      for (let f = 0; f < n; f++) {
        [t.a, t.b, t.c].forEach((v, k) => v.fromBufferAttribute(pos, ix ? ix.getX(f * 3 + k) : f * 3 + k).applyMatrix4(m));
        const box = new THREE.Box3().setFromPoints([t.a, t.b, t.c]).expandByScalar(0.003);
        for (let x = at(box.min.x); x <= at(box.max.x); x++) for (let y = at(box.min.y); y <= at(box.max.y); y++) for (let z = at(box.min.z); z <= at(box.max.z); z++) {
          for (const s of grid.get(`${x},${y},${z}`) ?? []) if (box.containsPoint(s.p) && t.closestPointToPoint(s.p, near).distanceTo(s.p) < s.r * 0.5) { const k = `${s.name} > ${mesh.name || mesh.parent?.name}`; found.set(k, (found.get(k) ?? 0) + 1); where.set(k, s.p); }
        }
      }
    }
  });
  // two cords may touch, never share the same place
  const lines = cords.map((c) => ({ c, pts: c.curve.getSpacedPoints(Math.ceil(c.length / 0.006)) }));
  lines.forEach(({ c, pts }, i) => lines.slice(i + 1).forEach((o) => {
    const inside = pts.filter((p, k) => k > 5 && k < pts.length - 5 && o.pts.some((q, j) => j > 5 && j < o.pts.length - 5 && p.distanceTo(q) < (c.radiusM + o.c.radiusM) * 0.7)).length;
    if (inside) found.set(`${c.meta.name} x ${o.c.meta.name}`, inside);
  }));
  disposeScene(built);
  return [...found].map(([k, v]) => `${enclosure}/${outletStandard}/${powerDomain}: ${k} (${v}${where.has(k) ? ` near ${where.get(k)!.toArray().map((n) => n.toFixed(3)).join(' ')}` : ''})`);
}

it('no power cord goes through a device, a shelf, a power strip, a distribution panel or another cord', async () => {
  const pack = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...pack, enabled: true }]);
  invalidatePackAssetRegistry();
  await loadRackAssets(['apc', 'rittal'], read);
  await loadBrandAssets(['chassis-actiontec-xg-99m', 'chassis-cisco-c9500-32c', 'chassis-cisco-c9300-48p-nm8x', 'chassis-dell-r760', 'chassis-juniper-mx204'] as never, read);
  await loadModuleAssets(['PWR-C1-715WAC-P', 'C9K-PWR-1600WAC-R'], read);
  const all: string[] = [];
  for (const domain of ['ac', 'mixed', 'dc']) for (const outlets of ['iec', 'cee7', 'nema5', 'bs1363']) all.push(...await hits('apc', outlets, domain));
  all.push(...await hits('rittal', 'cee7', 'mixed'));
  expect(all).toEqual([]);
}, 120_000);
