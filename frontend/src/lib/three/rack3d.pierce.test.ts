import { expect, it, vi } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { buildScene, disposeScene, type BuildOptions, type DeviceDef } from './rack3d';
import { getVisualChassis, invalidatePackAssetRegistry, loadBrandAssets } from './bootAssets';
import { devicePacksApi } from '@/api/client';
import { loadRackAssets } from './rackAssets';

const read = async (u: string) => { const b = await readFile(path.resolve(__dirname, '../../../public', u.replace(/^\//, ''))); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer; };
const MANAGER = 'chassis-panduit-wmpfse', SWITCH = 'chassis-cisco-c9300-48p-nm8x', CELL = 0.02;

/** Every triangle of the real cabinet and cable managers against every point of every data cable. */
it.each(['apc', 'apc-wide', 'vertiv-wide', 'apc-open4'])('%s: no data cable goes through a post, a rail, a ring or the fingers of a cable manager', async (enclosure) => {
  const pack = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...pack, enabled: true }]);
  invalidatePackAssetRegistry();
  await loadRackAssets([enclosure], read);
  await loadBrandAssets([MANAGER, SWITCH] as never, read);
  expect(getVisualChassis(SWITCH as never)).toBeDefined(); // with its real sockets, not the generic layout
  const dev = (id: string, u: number, kind: DeviceDef['kind'], ports: number, chassisAsset?: string) => ({ id, u, h: 1, kind, brand: 'T', model: 'T', accent: 0, chassis: 0, ports, ptype: 'rj45', chassisAsset }) as DeviceDef;
  const built = buildScene({
    racks: [{ key: 'A', enclosure, devices: [dev('m1', 39, 'duct', 0, MANAGER), dev('sw', 38, 'switch', 48, SWITCH), dev('m2', 36, 'duct', 0, MANAGER)] }, { key: 'B', enclosure, devices: [dev('far', 20, 'switch', 48)] }],
    links: [...Array.from({ length: 12 }, (_, k) => k), 12, 17, 23, 30, 38, 46, 47].map((k, i) => ({ a: ['sw', k], b: ['far', i], m: i === 7 ? 'os2' : 'cat6a', live: false })),
  } as BuildOptions);
  built.root.updateMatrixWorld(true);
  const rack = built.registry.racks.A!, grid = new Map<string, { p: THREE.Vector3; r: number; name: string }[]>(), at = (v: number) => Math.floor(v / CELL);
  for (const c of built.registry.cables.filter((q) => q.routePoints)) {
    for (const p of c.curve.getSpacedPoints(Math.ceil(c.length / 0.004))) {
      if (Math.abs(p.x - rack.x) > 0.42) continue;
      const k = `${at(p.x)},${at(p.y)},${at(p.z)}`;
      grid.set(k, [...(grid.get(k) ?? []), { p, r: c.radiusM, name: c.meta.name }]);
    }
  }
  const hits = new Map<string, number>(), t = new THREE.Triangle(), near = new THREE.Vector3(), m = new THREE.Matrix4();
  built.root.traverse((o) => {
    const mesh = o as THREE.InstancedMesh;
    if (!mesh.isMesh || !/shell__(main|rail)|manager-|wmpfse/.test(mesh.name)) return;
    for (let up: THREE.Object3D | null = mesh; up; up = up.parent) if (/door/i.test(up.name)) return;
    const pos = mesh.geometry.getAttribute('position'), ix = mesh.geometry.index, n = (ix ? ix.count : pos.count) / 3;
    for (let u = 0; u < (mesh.isInstancedMesh ? mesh.count : 1); u++) {
      if (mesh.isInstancedMesh) { mesh.getMatrixAt(u, m); m.premultiply(mesh.matrixWorld); } else m.copy(mesh.matrixWorld);
      for (let f = 0; f < n; f++) {
        [t.a, t.b, t.c].forEach((v, k) => v.fromBufferAttribute(pos, ix ? ix.getX(f * 3 + k) : f * 3 + k).applyMatrix4(m));
        const box = new THREE.Box3().setFromPoints([t.a, t.b, t.c]).expandByScalar(0.003);
        for (let x = at(box.min.x); x <= at(box.max.x); x++) for (let y = at(box.min.y); y <= at(box.max.y); y++) for (let z = at(box.min.z); z <= at(box.max.z); z++) {
          const list = grid.get(`${x},${y},${z}`) ?? [];
          for (const s of list) if (box.containsPoint(s.p) && t.closestPointToPoint(s.p, near).distanceTo(s.p) < s.r * 0.35) hits.set(`${s.name} ${mesh.name}`, (hits.get(`${s.name} ${mesh.name}`) ?? 0) + 1);
        }
      }
    }
  });
  // each of them climbs on the side its port is on, through the opening in the roof there
  const sides = built.registry.cables.filter((q) => q.routePoints).map((c) => Math.sign(c.curve.getSpacedPoints(400).find((p) => p.y > rack.h && Math.abs(p.x - rack.x) < rack.w / 2 + 0.02)!.x - rack.x));
  const ports = built.registry.cables.filter((q) => q.routePoints).map((c) => c.curve.getPointAt(0).x - rack.x);
  expect(sides.filter((s, i) => Math.abs(ports[i]!) > 0.06 && s !== Math.sign(ports[i]!))).toEqual([]);
  expect(new Set(sides).size).toBe(2);
  disposeScene(built);
  expect([...hits]).toEqual([]);
}, 60_000);
