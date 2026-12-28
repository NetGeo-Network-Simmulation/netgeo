import { expect, it, vi } from 'vitest';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { NON_NETWORK_SOCKET, buildScene, disposeScene, type BuildOptions, type DeviceDef } from './rack3d';
import * as THREE from 'three';
import { getVisualChassis, invalidatePackAssetRegistry, loadBootAssets, loadBrandAssets } from './bootAssets';
import { loadModuleAssets } from './moduleAssets';
import { devicePacksApi } from '@/api/client';
import { glbFile } from './testGlbPath';

const read = async (url: string) => { const b = await readFile(glbFile(url)); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer; };

/** The sockets a model says it has, in the order of its interfaces. */
function sockets(asset: string): THREE.Vector3[] {
  const out: { n: number; p: THREE.Vector3 }[] = [], model = getVisualChassis(asset as never);
  model?.updateMatrixWorld(true);
  model?.traverse((o) => { if (/^port_\d+$/.test(o.name) && !NON_NETWORK_SOCKET.has(o.userData.type)) out.push({ n: o.userData.ordinal as number, p: o.getWorldPosition(new THREE.Vector3()) }); });
  return out.sort((a, b) => a.n - b.n).map((q) => q.p);
}

/** A plug goes into the socket with the number of its interface: never between two sockets, never into a neighbour. */
it('puts every port of every vendor model in the socket the model draws for it', async () => {
  const packs = path.resolve(__dirname, '../../../../network/devices/packs');
  const manifests = (await Promise.all((await readdir(packs)).map((d) => readFile(path.join(packs, d, 'manifest.json'), 'utf8').then((t) => ({ ...JSON.parse(t), enabled: true }), () => null)))).filter(Boolean);
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue(manifests);
  invalidatePackAssetRegistry();
  const assets = [...new Set(JSON.stringify(manifests).match(/chassis-[a-z0-9-]+/g))];
  await loadBrandAssets(assets as never, read);
  const wrong: string[] = [];
  let seen = 0;
  for (const asset of assets) {
    const drawn = sockets(asset);
    if (!drawn.length) continue;
    seen += 1;
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [{ id: 'd', u: 20, h: 2, kind: 'switch', brand: 'T', model: 'T', accent: 0, chassis: 0, ports: drawn.length, ptype: 'rj45', chassisAsset: asset, powerInlets: [] }] }], links: [] } as unknown as BuildOptions);
    const refs = built.registry.devices.d!.portRefs, off = Math.max(...drawn.map((p, k) => (refs[k] ? Math.hypot(refs[k]!.x - p.x, refs[k]!.y - p.y) : 1)));
    if (off > 0.0015 || new Set(drawn.map((p) => p.toArray().map((v) => v.toFixed(4)).join())).size < drawn.length) wrong.push(`${asset} ${(off * 1000).toFixed(1)} mm`);
    disposeScene(built);
  }
  expect(seen).toBeGreaterThan(120);
  expect(wrong).toEqual([]);
}, 60_000);

it('keeps the 48 jacks of a C9300 on their own numbers when an uplink module adds ports', async () => {
  const asset = 'chassis-cisco-c9300-48p-nm8x', jacks = sockets(asset);
  await loadModuleAssets(['C9300-NM-8X'], read);
  const names = [...jacks.map((_, k) => `GigabitEthernet1/0/${k + 1}`), ...Array.from({ length: 8 }, (_, k) => `TenGigabitEthernet1/1/${k + 1}`)];
  const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [{ id: 'd', u: 20, h: 1, kind: 'switch', brand: 'T', model: 'T', accent: 0, chassis: 0, ports: 56, portNames: names, ptype: 'rj45', chassisAsset: asset, moduleMounts: [{ slotId: 'nm', part: 'C9300-NM-8X' }] } as DeviceDef] }], links: [] } as BuildOptions);
  const refs = built.registry.devices.d!.portRefs;
  jacks.forEach(({ x, y }, k) => expect(Math.hypot(refs[k]!.x - x, refs[k]!.y - y), names[k]).toBeLessThan(0.0015));
  const uplinks = Array.from({ length: 8 }, (_, k) => refs[48 + k]!);
  for (const p of uplinks) expect(p.x).toBeGreaterThan(0.146); // inside the module, 69 mm wide around x = 181 mm
  expect(new Set(uplinks.map((p) => `${p.x.toFixed(4)},${p.y.toFixed(4)}`)).size).toBe(8);
  expect(new Set(uplinks.map((p) => p.y.toFixed(4))).size).toBe(2);
  disposeScene(built);
}, 30_000);

it('holds a plug straight in its socket at the end of a long cable', async () => {
  await loadBootAssets(read);
  const dev = (id: string) => ({ id, u: 38, h: 1, kind: 'switch', brand: 'T', model: 'T', accent: 0, chassis: 0, ports: 48, ptype: 'rj45' }) as DeviceDef;
  const racks = Array.from({ length: 9 }, (_, k) => ({ key: `R${k}`, enclosure: 'apc', devices: [dev(`d${k}`)] }));
  const built = buildScene({ racks, links: [0, 5, 13, 24].map((k) => ({ a: ['d0', k], b: ['d8', k], m: 'cat6a', live: false })) } as BuildOptions);
  const plugs = built.root.getObjectByName('boot-instanced-rj45') as THREE.InstancedMesh, m = new THREE.Matrix4(), axis = new THREE.Vector3();
  expect(Math.min(...built.registry.cables.filter((c) => c.routePoints).map((c) => c.length))).toBeGreaterThan(7);
  expect(plugs.count).toBe(8);
  for (let k = 0; k < plugs.count; k++) { plugs.getMatrixAt(k, m); axis.setFromMatrixColumn(m, 1).normalize(); expect(Math.abs(axis.z)).toBeGreaterThan(Math.cos((5 * Math.PI) / 180)); }
  disposeScene(built);
}, 30_000);
